"""AI Primer Agent (C:\\Development\\AI\\AI Agents\\AI Primer Agent\\bin\\dev_hub.py).
Single-window tabless Core Console (Embedded Cline + Project Explorer) with IT Services,
WordPress & Websites, Python, PowerShell, PHP, C / C++, Excel VBA, and C# / VB.NET support."""

from __future__ import annotations

import argparse
import atexit
import contextlib
import ctypes
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.parse
import webbrowser
from pathlib import Path
from tkinter import filedialog, font as tkfont, messagebox, scrolledtext, simpledialog, ttk
from typing import Any

if sys.platform == "win32":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))
import storage as _hp  # noqa: E402

BIN_DIR = _hp.get_bin_dir()
IDE_ROOT = _hp.get_app_root()
_BUNDLE_ROOT = _hp.get_bundle_root()
for p in (BIN_DIR, IDE_ROOT / "SysAdmin", _hp.get_sysadmin_bin_dir(), _BUNDLE_ROOT / "SysAdmin", _BUNDLE_ROOT / "SysAdmin" / "bin"):
    if p.is_dir() and str(p) not in sys.path:
        sys.path.insert(0, str(p))

import workspace as bk  # noqa: E402
import ui_views as chat_ui  # noqa: E402
messagebox = chat_ui.centered_messagebox  # Center all error/info/warning/question dialogs over main app window
import ui_views as setup_ui  # noqa: E402
import cline as ecl  # noqa: E402
import workspace as inst  # noqa: E402
import cline as hpb  # noqa: E402
import ui_views as pb_ui  # noqa: E402
import llm as pllm  # noqa: E402
import workspace as proj  # noqa: E402
import ui_views as wiz_ui  # noqa: E402
import workspace as app_upd  # noqa: E402


def compute_startup_window_size(
    screen_w: int,
    screen_h: int,
    wa_w: int,
    wa_h: int,
    min_w: int,
    min_h: int,
    pad: int = 40,
) -> tuple[int, int, int, int]:
    """Compute (init_w, init_h, eff_min_w, eff_min_h) occupying >=80% of screen W & H
    (clamped cleanly inside work area) while preserving screen aspect ratio capped at 16:9
    (1.778; keeps 3:2 on 3:2 displays) without auto-stretching beyond that ratio at startup."""
    sw = max(1, int(screen_w or wa_w or 1920))
    sh = max(1, int(screen_h or wa_h or 1080))
    max_w = max(320, int(wa_w) - int(pad))
    max_h = max(240, int(wa_h) - int(pad))

    screen_ar = sw / float(sh)
    target_ar = min(screen_ar, 16.0 / 9.0)

    req80_w = int(round(sw * 0.80))
    req80_h = int(round(sh * 0.80))

    # Height required to meet >=80% of BOTH screen width & height (and min_w/min_h) at exact target_ar
    need_w = max(req80_w, int(min_w))
    need_h = max(req80_h, int(min_h), int(round(need_w / target_ar)))

    # Clamp inside usable work area strictly along target_ar (never stretch one axis beyond target_ar)
    max_h_for_w = int(round(max_w / target_ar))
    init_h = max(240, min(need_h, max_h, max_h_for_w))
    init_w = max(320, min(max_w, int(round(init_h * target_ar))))

    # Ensure minsize never forces Tk to stretch the startup window past target_ar
    eff_min_w = min(int(min_w), init_w)
    eff_min_h = min(int(min_h), init_h)
    return init_w, init_h, eff_min_w, eff_min_h


BRAG_DOT_HEX: dict[str, str] = {
    "blue": "#1d4ed8",
    "green": "#1e9e46",
    "amber": "#e69500",
    "red": "#d32f2f",
    "gray": "#9aa5b1",
}

# Strict mathematical pure greyscale (R == G == B) — zero green/blue/warm tint on any monitor
UI_BG = "#f2f2f2"
UI_CARD_BG = "#ffffff"
UI_HDR_BG = "#e6e6e6"
UI_BAR_BG = "#ececec"
UI_SASH_BG = "#cccccc"

BTN_EN_BG, BTN_EN_FG = "#e6e6e6", "#000000"
BTN_EN_ACT = "#d6d6d6"
BTN_DIS_BG, BTN_DIS_FG = "#f4f4f4", "#888888"

BRAG_STATUS_FG: dict[str, str] = {
    "blue": "#1d4ed8",
    "green": "#1e7a46",
    "amber": "#b45309",
    "red": "#c62828",
    "gray": "#5c636a",
}


def status_word_fg(value: str) -> str:
    """Return bold BRAG foreground ONLY for explicit status words; black (#000000) otherwise."""
    low = (value or "").strip().lower()
    if low in ("blue", "completed"):
        return BRAG_STATUS_FG["blue"]
    if low in ("green", "ready", "pass", "passed", "enabled", "on schedule"):
        return BRAG_STATUS_FG["green"]
    if low in ("amber", "warning", "partial", "not on schedule"):
        return BRAG_STATUS_FG["amber"]
    if low in ("red", "error", "fail", "failed", "offline", "off-line"):
        return BRAG_STATUS_FG["red"]
    return "#000000"


class ToggleSwitch(tk.Canvas):
    """Pure-Tkinter pill slider switch linked to a tk.BooleanVar (supports disabled/offline states & caption label)."""

    def __init__(
        self,
        parent: tk.Misc,
        variable: tk.BooleanVar,
        command=None,
        width: int = 38,
        height: int = 20,
        on_color: str = "#1e7a46",
        off_color: str = "#b8b8b8",
        external_toggle: bool = False,
        caption_lbl: tk.Label | None = None,
    ) -> None:
        bg = parent.cget("bg") if isinstance(parent, (tk.Frame, tk.Tk, tk.Toplevel)) else UI_BG
        super().__init__(parent, width=width, height=height, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self._var = variable
        self._command = command
        self._sw_w = int(width)
        self._sw_h = int(height)
        self._on_color = on_color
        self._off_color = off_color
        self._external_toggle = bool(external_toggle)
        self._state = "normal"
        self._offline = False
        self._offline_color = "#c62828"
        self._text = ""
        self._fg = "#000000"
        self._last_draw_sig: tuple | None = None
        self._items_ready: bool = False
        self.caption_lbl = caption_lbl
        self.bind("<Button-1>", self._on_click)
        if self.caption_lbl is not None:
            self.caption_lbl.bind("<Button-1>", self._on_click)
        self._trace_id = self._var.trace_add("write", lambda *_a: self.redraw())
        self.redraw()

    def set_status(
        self,
        on: bool,
        *,
        state: str = "normal",
        text: str = "",
        fg: str = "#000000",
        offline: bool = False,
        offline_color: str = "#c62828",
    ) -> None:
        """Update visual value, enabled/disabled/offline state, pill color, and linked caption cleanly."""
        new_state = "disabled" if state == "disabled" else "normal"
        new_off = bool(offline)
        new_off_col = str(offline_color or "#c62828")
        new_txt = str(text)
        new_fg = str(fg)
        changed = (
            self._state != new_state
            or self._offline != new_off
            or self._offline_color != new_off_col
            or self._text != new_txt
            or self._fg != new_fg
            or bool(self._var.get()) != bool(on)
        )
        if not changed:
            return
        self._state = new_state
        self._offline = new_off
        self._offline_color = new_off_col
        self._text = new_txt
        self._fg = new_fg
        cur = "arrow" if self._state == "disabled" else "hand2"
        try:
            super().configure(cursor=cur)
        except tk.TclError:
            pass
        if bool(self._var.get()) != bool(on):
            self._var.set(bool(on))
        if self.caption_lbl is not None:
            try:
                self.caption_lbl.configure(text=self._text, fg=self._fg, cursor=cur)
            except tk.TclError:
                pass
        self.redraw()

    def cget(self, key: str):  # type: ignore[override]
        if key == "text":
            return self._text
        if key == "state":
            return self._state
        if key == "fg":
            return self._fg
        if key == "pill_color":
            if self._offline:
                return self._offline_color
            return self._on_color if bool(self._var.get()) else self._off_color
        return super().cget(key)

    def _on_click(self, _event=None) -> None:
        if self._state == "disabled":
            return
        if self._external_toggle:
            if self._command:
                self._command()
            return
        self._var.set(not bool(self._var.get()))
        self.redraw()
        if self._command:
            self._command()

    def redraw(self) -> None:
        try:
            on = bool(self._var.get()) and (not self._offline)
            sig = (on, self._state, self._offline, self._offline_color)
            if self._items_ready and sig == self._last_draw_sig:
                return
            self._last_draw_sig = sig
            w, h = self._sw_w, self._sw_h
            r = max(4, (h - 2) // 2)
            if self._offline:
                fill = self._offline_color
                outline = self._offline_color
            elif self._state == "disabled":
                fill = "#d8d8d8"
                outline = "#b0b0b0"
            else:
                fill = self._on_color if on else self._off_color
                outline = fill
            pad = 3
            d = h - 2 * pad
            kx = (w - pad - d) if on else pad
            if not self._items_ready:
                self.delete("all")
                self._it_l = self.create_oval(1, 1, 1 + 2 * r, h - 1, fill=fill, outline=outline)
                self._it_r = self.create_oval(w - 1 - 2 * r, 1, w - 1, h - 1, fill=fill, outline=outline)
                self._it_m = self.create_rectangle(1 + r, 1, w - 1 - r, h - 1, fill=fill, outline=fill)
                self._it_k = self.create_oval(kx, pad, kx + d, pad + d, fill="#ffffff", outline="#888888", width=1)
                self._items_ready = True
            else:
                self.itemconfigure(self._it_l, fill=fill, outline=outline)
                self.itemconfigure(self._it_r, fill=fill, outline=outline)
                self.itemconfigure(self._it_m, fill=fill, outline=fill)
                self.coords(self._it_k, kx, pad, kx + d, pad + d)
        except tk.TclError:
            pass






LLM_SRV_OPT_DEPLOY_LOCAL = "Deploy LocalLLM (Download & Install)..."
LLM_SRV_OPT_MANUAL_LOCAL_LAN = "Manual: Local / LAN LLM Server..."
LLM_SRV_OPT_MAJOR_CLOUD = "Internet Hosted LLM Provider (Major Providers)..."
LLM_SRV_OPT_MANUAL_CLOUD = "Manual: Internet Hosted LLM Provider (Custom)..."
LLM_SRV_SPECIAL_OPTS = (
    LLM_SRV_OPT_DEPLOY_LOCAL,
    LLM_SRV_OPT_MANUAL_LOCAL_LAN,
    LLM_SRV_OPT_MAJOR_CLOUD,
    LLM_SRV_OPT_MANUAL_CLOUD,
)
MAJOR_INTERNET_LLM_PROVIDERS: dict[str, tuple[str, str, str]] = {
    "OpenAI": ("openai", "https://api.openai.com/v1", "gpt-4.1-mini"),
    "Anthropic (Claude)": ("anthropic", "https://api.anthropic.com/v1", "claude-sonnet-4-20250514"),
    "Google Gemini": ("gemini", "", "gemini-2.5-flash"),
    "DeepSeek": ("openai", "https://api.deepseek.com/v1", "deepseek-chat"),
    "Mistral": ("openai", "https://api.mistral.ai/v1", "mistral-large-latest"),
    "Groq": ("openai", "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
    "OpenRouter": ("openai", "https://openrouter.ai/api/v1", "qwen/qwen3-32b"),
    "xAI (Grok)": ("openai", "https://api.x.ai/v1", "grok-3-mini"),
}


def _match_major_internet_provider(name: str, provider: str = "", base_url: str = "") -> str:
    """Return matching key in MAJOR_INTERNET_LLM_PROVIDERS if the slot matches a major cloud provider, else ''."""
    nm_l = (name or "").strip().lower()
    pv_l = (provider or "").strip().lower()
    bu_l = (base_url or "").strip().rstrip("/").lower()
    for lbl, (mpv, mbu, _mdef) in MAJOR_INTERNET_LLM_PROVIDERS.items():
        lbl_l = lbl.lower()
        base_lbl = lbl_l.split("(", 1)[0].strip()
        if nm_l and (nm_l == lbl_l or nm_l == base_lbl or (base_lbl in nm_l and len(base_lbl) >= 4)):
            return lbl
        if mbu and bu_l and bu_l.startswith(mbu.rstrip("/").lower()):
            return lbl
        if pv_l == "gemini" and mpv == "gemini":
            return lbl
        if pv_l == "anthropic" and mpv == "anthropic" and (not bu_l or "anthropic.com" in bu_l):
            return lbl
    return ""


class DevSysAdminHubApp(tk.Tk):
    """Streamlined single-window Core Console (Embedded Cline + Project Explorer + Inline Enhancements)."""

    LLM_HEALTH_POLL_MS: int = 30_000
    MAX_LISTED_LLMS: int = 3

    def __init__(
        self,
        initial_topic: str = "IT Services",
        start_hidden: bool = False,
        explicit_topic: bool = False,
        db_path: Path | None = None,
        log_dir: Path | None = None,
        initial_work_dir: str = "",
    ):
        super().__init__()
        self._boot_t0 = os.times().elapsed if hasattr(os, "times") else 0.0
        # Keep window 100% invisible & withdrawn while building widgets & painting first frame (zero ghost outline)
        try:
            self.attributes("-alpha", 0.0)
        except Exception:
            pass
        self.withdraw()
        self._active_app_profile = bk.get_active_app_profile()
        app_title = str((self._active_app_profile or {}).get("app_name") or "AI Primer Agent")
        self.title(app_title)
        self._apply_monochrome_theme()
        self._dpi_scale = max(1.0, self.winfo_fpixels("1i") / 96.0)
        self._start_hidden = start_hidden
        self._db_path: Path | None = db_path
        self._log_dir: Path | None = log_dir
        _iw_raw = str(initial_work_dir or "").strip()
        self._launch_work_dir: str = str(Path(_iw_raw).expanduser().resolve()) if (_iw_raw and Path(_iw_raw).expanduser().is_dir()) else ""
        if self._launch_work_dir and not start_hidden:
            try:
                os.chdir(self._launch_work_dir)
            except OSError:
                pass
        self._test_proc: subprocess.Popen | None = None
        self._hb_last: float = 0.0
        self._diag_in_flight: bool = False
        self._diag_caller = None

        self._q: queue.Queue = queue.Queue()
        self._chat_proc: subprocess.Popen | None = None
        self._conv_id: str | None = None
        self._cline_started_with_router: bool = False
        self._verify_plan_busy: bool = False
        self._trace: list[str] = []
        self._slots: list[SlotFrame] = []
        self._target_hdrs: list[tk.Label] = []
        self._setup_lbls: dict[str, tk.Label] = {}
        self._setup_states: dict[str, str] = {}
        self._install_btns: dict[str, tk.Widget] = {}
        self._install_btn_widgets: dict[str, tk.Button] = {}
        self._update_btns: dict[str, tk.Widget] = {}
        self._update_btn_widgets: dict[str, tk.Button] = {}
        self._setup_busy: bool = False
        self._start_btns: dict[str, tk.Widget] = {}
        self._stop_btns: dict[str, tk.Widget] = {}
        self._models_btns: dict[str, tk.Widget] = {}
        self._started_portable_llm: bool = False
        self._local_llm_toggle_busy: str = ""
        self._closing: bool = False
        self._closing_event: threading.Event = threading.Event()
        self._poll_queue_job: str | None = None
        self._session_sync_job: str | None = None
        self._hb_job: str | None = None
        self._auto_vars: dict[str, tk.BooleanVar] = {}
        self._auto_chks: dict[str, ttk.Checkbutton] = {}
        self._updates: dict[str, dict] = {}
        self._hover_after: str | None = None
        self._last_health_id: str = ""
        self._llm_ready: tuple[bool, str] = (False, "Checking active LLM...")
        self._led_states: dict[str, str] = {}
        self._console_rag: str = "green"
        self._synced_stamp: str = ""
        self._native_opened: bool = False
        self._last_llm_sig: str = ""
        self._prev_llm_desc: str = ""
        self._llm_switched: bool = False
        self._chat_turns: list[tuple[str, str]] = []
        self._chat_busy: bool = False
        self._chat_cancel_ev: threading.Event | None = None
        self._snapped_hwnd: int = 0
        self._snapped_manual_width: bool = False
        self._last_snapped_w: int = 0
        self._last_hub_rect: tuple[int, int, int, int] | None = None
        self._snap_after: str | None = None

        platform = bk.normalize_project_type(initial_topic)
        self.platform_var = tk.StringVar(value=platform)
        self.topic_var = self.platform_var  # alias for any legacy callers
        self.topic_dir_var = tk.StringVar(value=bk.PLATFORMS[platform]["dir"])
        self.port_dir_v = tk.StringVar(value=str(IDE_ROOT))
        self._project_name: str = Path(bk.PLATFORMS[platform]["dir"]).name
        self._task_name: str = ""
        self._task_dir: str = ""
        self._task_dirty: bool = False
        self._saved_draft_text: str = ""
        self._task_llm: dict = {}
        self._task_buttons: dict[str, tuple[tk.Button, tk.Button, tk.Label, str, int]] = {}
        self._pm_selected: tuple[str, int] | None = None
        self._pm_snapshot: dict | None = None
        self._pm_loading_form: bool = False
        self._pm_node_map: dict[str, tuple[str, int]] = {}
        self._llm_slots: list[dict] = []
        self._llm_slot_cards: list[dict] = []
        self._llm_slot_states: dict[int, tuple[str, str]] = {}
        self._known_llm_servers: list[dict] = []
        self._vault_path: Path | None = None
        self._llm_in_use_slot: int | None = None
        self._llm_in_use_badges: dict[int, tk.Label] = {}
        self._console_llm_toggle_btns: dict[int, tk.Button] = {}
        self._llm_menu_en_vars: dict[int, tk.BooleanVar] = {}
        self._llm_probe_in_flight: bool = False
        self._llm_probe_gen: int = 0
        self._llm_probe_pending: bool = False
        self._llm_probe_applied_once: bool = False
        self._llm_health_poll_job: str | None = None
        self._llm_menu_avail_sig: tuple | None = None
        self._llm_ui_update_count: int = 0
        self._agent_cli_cache: dict[str, str | None] = {}
        self._llm_choice_map: dict[str, int | None] = {"Auto Select": None}
        self._llm_sel_vars: dict[int, tk.BooleanVar] = {}
        self._llm_auto_var: tk.BooleanVar = tk.BooleanVar(value=True)
        self._extra_folders: list[str] = []
        self._folder_row_widgets: list[tk.Widget] = []
        self._ctx_hover_widgets: list[tk.Widget] = []
        self.web_srv_var = tk.StringVar(value=bk.WEB_SERVERS[0])
        self.db_var = tk.StringVar(value=bk.DATABASES[0])
        self.console_project_var = tk.StringVar(value="")
        self.console_task_var = tk.StringVar(value="(No Active Task)")
        self.console_platform_var = tk.StringVar(value=self.platform_var.get())
        self.pm_flt_platform = tk.StringVar(value="All Project Types")
        self.pm_flt_topic = self.pm_flt_platform
        self.pm_flt_target = tk.StringVar(value="All Workspaces")
        self._console_project_map: dict[str, dict] = {}
        self._console_task_map: dict[str, dict] = {}
        self._dev_session_id: str = f"dev_{os.getpid()}"
        self._ui_ready: bool = False
        self._building_ui: bool = True
        self._ctx_structure_sig: tuple | None = None
        self._ctx_row_rebuilds: int = 0
        self._extra_platforms: list[str] = []
        self._thinking_state: dict = {"phase": "done"}
        self._thinking_pulse_job: str | None = None
        self._thinking_pulse_on: bool = False
        self._workspace_hidden: bool = False
        self._disabled_target_slots: set[int] = set()
        self._console_hidden_llm_slots: set[int] = set()
        self._console_show_transcript: bool = False
        self._restoring_session_prefs: bool = False
        self._verified_plan_hashes: dict[str, str] = {}
        self._current_plan_hash: str = ""
        self._pending_verify_scope_key: str = ""
        self._pending_verify_plan_hash: str = ""
        self._latest_update_info: dict | None = None
        self._app_update_checking: bool = False
        self._app_update_job: str | None = None
        self._db_admin_tab_idx: int = 1
        self._test_admin_tab_idx: int = 1

        self._default_help = "Hover over any control or indicator to see its status and what it does."
        self.help_var = tk.StringVar(value=self._default_help)
        self._hover_tips: dict[tk.Widget, str] = {}

        # Pack bottom help bar BEFORE expanding single unified Console frame (no tab strip -> recovers vertical space)
        self._build_help_bar()
        self._main_host = ttk.Frame(self)
        self._main_host.pack(fill="both", expand=True, padx=6, pady=(4, 4))
        self.nb = None
        self._build_console_tab()
        self._apply_min_geometry()

        if not start_hidden:
            bk.cleanup_stale_gemini_relay()
            bk.init_db(self._db_path)
        self._load_llm_slots_ui()
        self._refresh_llm_bar()
        if self._launch_work_dir:
            self.open_project_dir(self._launch_work_dir, prompt_init=False, exact_dir=True)
        else:
            restored_proj = "" if (start_hidden or explicit_topic) else bk.load_last_project()
            if restored_proj:
                self.open_project_dir(restored_proj, prompt_init=False)
            else:
                if not start_hidden:
                    try:
                        has_model = any(s.get("enabled", 1) and (s.get("model") or "").strip() for s in (self._llm_slots or []))
                        if not has_model:
                            best_local = pllm.pick_best_local_model(IDE_ROOT)
                            if best_local:
                                s1 = next((s for s in self._llm_slots if int(s.get("slot") or 0) == 1), None)
                                if s1 is not None:
                                    bk.save_llm_server_db(
                                        1, name=s1.get("name") or "Local LLM", tier="Local", provider="openai",
                                        base_url=best_local["base_url"], model=best_local["model"],
                                        enabled=1, db_path=self._db_path,
                                    )
                                    self._load_llm_slots_ui()
                                    self._refresh_llm_bar()
                    except Exception:
                        pass
                self._on_topic_change(reset_dir=False)
        # Restore persisted Cline session user settings (selected LLM, active Task, Right Pane, Plan/Act, collapsed panel, verified plan hashes)
        if not start_hidden:
            self.restore_cline_session_prefs(restore_layout=True)
        # Single consolidated Active Workspace build + Cline panel mount BEFORE first paint (zero startup flicker)
        self._building_ui = False
        self._refresh_context_strip()
        self._sync_console_view_mode(launch_cline=False)
        self._sync_verify_plan_btn()
        self.bind("<FocusIn>", lambda _e: self._sync_cline_session(auto=True))
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._poll_queue_job = self.after(100, self._poll_queue)
        self._session_sync_job = self.after(2500, self._poll_session_sync)
        if not start_hidden:
            self._hb_last = os.times().elapsed if hasattr(os, "times") else 0.0
            self._hb_job = self.after(1500, self._check_ui_heartbeat)
            self._llm_health_poll_job = self.after(self.LLM_HEALTH_POLL_MS, self._poll_llm_health)
            self._audit_event("system", "startup", "ok", {"topic": self.topic_var.get()})
        self.update_idletasks()
        self._autosize_ctx_box(max_items=8)
        self.update_idletasks()
        if not start_hidden:
            self.deiconify()
            self.update()
            try:
                self.attributes("-alpha", 1.0)
            except Exception:
                pass
            self._ui_ready = True
            self.after(40, self._post_startup_hydrate)
        else:
            self._ui_ready = True

    def _apply_startup_defaults(self, *, data_dir: Path | None = None) -> None:
        """Apply startup defaults (Web Search ON & Cline Plan Mode ON) while honoring explicit saved user toggles."""
        try:
            bk.register_portable_web_search_mcp(IDE_ROOT)
            bk.register_portable_docs_mcp(IDE_ROOT, data_dir=data_dir)
            bk.register_portable_self_repair_mcp(IDE_ROOT, data_dir=data_dir)
            prof = getattr(self, "_active_app_profile", None)
            if (prof is None) or bool(prof.get("include_remote_access", True)):
                bk.register_portable_remote_ops_mcp(IDE_ROOT, data_dir=data_dir)
            if (prof is None) or bool(prof.get("include_open_interpreter", False)):
                bk.register_portable_open_interpreter_mcp(IDE_ROOT, data_dir=data_dir)
        except Exception:
            pass
        try:
            saved_web = bk.get_app_kv("web_search_user_pref", "", db_path=self._db_path) if data_dir is None else ""
            want_web = (saved_web != "0") if saved_web in ("0", "1") else True
            web_on = bk.set_web_search_enabled(want_web, data_dir=data_dir)
            self.web_var.set(bool(web_on))
        except Exception:
            self.web_var.set(True)
        want_mode = "Plan"
        if data_dir is None:
            saved_prefs = self._load_cline_session_prefs_dict()
            sm = str(saved_prefs.get("cline_mode") or "").strip()
            if sm in ("Plan", "Act"):
                want_mode = sm
        self._set_cline_mode(want_mode, send_key=False, data_dir=data_dir)

    def _post_startup_hydrate(self) -> None:
        """Deferred post-render hydration: enforce startup defaults, start LocalLLM & Auto-Router, and launch Embedded Cline."""
        if self._start_hidden:
            return
        self._apply_startup_defaults()
        self._ensure_portable_llm_on_startup()
        self._ensure_auto_router()
        self._sync_console_view_mode(launch_cline=(self.agent_var.get() == "Cline"))
        inst_root = _hp.get_install_root()
        if (inst_root / "AI_Primer_Agent.exe").is_file() and not (inst_root / "AI_Primer_Agent.lnk").is_file():
            threading.Thread(
                target=lambda r=inst_root: _hp.ensure_app_launch_shortcut(r),
                name="ensure-shortcut", daemon=True,
            ).start()
        try:
            self._app_update_job = self.after(3500, lambda: self.check_for_app_updates(force=False))
        except tk.TclError:
            pass

    def _on_app_update_badge_click(self, _event=None) -> None:
        info = self._latest_update_info
        if isinstance(info, dict) and info.get("update_available"):
            self.open_app_update_dialog(info)
        else:
            self.check_for_app_updates(force=True)

    def check_for_app_updates(self, *, force: bool = False) -> bool:
        """Check GitHub (downsway-uk/AI-Primer-Agent) in the background for a newer AI Primer Agent release."""
        if self._closing or self._app_update_checking:
            return False
        if (not force) and self._start_hidden:
            return False
        if not force:
            try:
                last_ts = float(bk.get_app_kv("app_update_last_check_ts", "0", db_path=self._db_path) or "0")
                if last_ts > 0 and (time.time() - last_ts) < app_upd.UPDATE_CHECK_COOLDOWN_SEC:
                    return False
            except Exception:
                pass
        self._app_update_checking = True
        if hasattr(self, "app_update_badge_lbl"):
            try:
                self.app_update_badge_lbl.configure(text="Checking updates...", fg="#4b5563", bg=UI_BAR_BG, highlightthickness=0)
            except tk.TclError:
                pass
        root = Path(_hp.get_install_root())
        db_p = self._db_path

        def _worker() -> None:
            try:
                res = app_upd.check_for_app_update(app_root=root)
                if res.get("ok"):
                    try:
                        bk.set_app_kv("app_update_last_check_ts", str(int(time.time())), db_path=db_p)
                    except Exception:
                        pass
            except Exception as ex:
                res = {"ok": False, "update_available": False, "error": str(ex), "summary": f"Update check failed: {ex}"}
            finally:
                self._app_update_checking = False
            if not self._closing:
                self._q.put(("app_update_checked", (res, bool(force))))

        threading.Thread(target=_worker, name="app-update-check", daemon=True).start()
        return True

    def _apply_app_update_result(self, res: dict, *, manual: bool = False) -> None:
        """Update bottom version/update badge and optional top notification banner from a check result."""
        self._latest_update_info = dict(res or {})
        avail = bool(res.get("ok") and res.get("update_available"))
        uid = str(res.get("update_id") or "").strip()
        skipped_id = ""
        try:
            skipped_id = str(bk.get_app_kv("app_update_skipped_id", "", db_path=self._db_path) or "").strip()
        except Exception:
            pass
        is_skipped = bool(uid and skipped_id and uid == skipped_id)
        if hasattr(self, "app_update_badge_lbl"):
            try:
                if avail:
                    lat_v = str(res.get("latest_version") or "").strip()
                    lbl_t = f"Update Available (v{lat_v}) \u2197" if lat_v else "Update Available \u2197"
                    self.app_update_badge_lbl.configure(
                        text=lbl_t, fg="#1d4ed8", bg="#e8f0fe",
                        highlightthickness=1, highlightbackground="#93c5fd",
                    )
                    self._hover_tips[self.app_update_badge_lbl] = (
                        f"Newer AI Primer Agent available on GitHub ({res.get('summary', '')}). Click to upgrade."
                    )
                else:
                    self.app_update_badge_lbl.configure(
                        text=f"v{app_upd.APP_VERSION}", fg="#4b5563", bg=UI_BAR_BG, highlightthickness=0,
                    )
                    self._hover_tips[self.app_update_badge_lbl] = (
                        f"AI Primer Agent v{app_upd.APP_VERSION} — Click to check GitHub for updates."
                    )
            except tk.TclError:
                pass
        if avail and (manual or not is_skipped):
            self._show_app_update_banner(res)
            if manual and not self._start_hidden:
                self.open_app_update_dialog(res)
        elif manual:
            self._dismiss_app_update_banner()
            msg = str(res.get("summary") or f"AI Primer Agent v{app_upd.APP_VERSION} is up to date.")
            if not res.get("ok") and res.get("error"):
                msg = f"Could not check GitHub for updates: {res['error']}"
            self.help_var.set(msg)
            if not self._start_hidden:
                messagebox.showinfo("AI Primer Agent Updates", msg, parent=self)

    def _show_app_update_banner(self, info: dict) -> None:
        bar = getattr(self, "_update_banner_bar", None)
        if bar is None:
            return
        lat_v = str(info.get("latest_version") or "latest")
        summ = str(info.get("summary") or "").strip()
        self._update_banner_var.set(
            f"AI Primer Agent v{lat_v} is available on GitHub" + (f" — {summ[:90]}" if summ else "")
        )
        try:
            if not bar.winfo_manager():
                bar.pack(fill="x", pady=(0, 3), before=self.console_paned)
            if not self._start_hidden and hasattr(self, "_sync_split_overlays"):
                self.after_idle(self._sync_split_overlays)
        except tk.TclError:
            pass

    def _dismiss_app_update_banner(self) -> None:
        bar = getattr(self, "_update_banner_bar", None)
        if bar is None:
            return
        try:
            if bar.winfo_manager():
                bar.pack_forget()
            if not self._start_hidden and hasattr(self, "_sync_split_overlays"):
                self.after_idle(self._sync_split_overlays)
        except tk.TclError:
            pass

    def _skip_app_update(self, update_id: str) -> None:
        uid = str(update_id or "").strip()
        if uid:
            try:
                bk.set_app_kv("app_update_skipped_id", uid, db_path=self._db_path)
            except Exception:
                pass
        self._dismiss_app_update_banner()

    def open_app_update_dialog(self, info: dict | None = None) -> app_upd.AppUpdateDialog | None:
        eff = dict(info or self._latest_update_info or {})
        if not eff:
            self.check_for_app_updates(force=True)
            return None
        return app_upd.AppUpdateDialog(
            self, eff, app_root=_hp.get_install_root(), on_skip=self._skip_app_update, on_trigger_exit=self._on_close,
        )

    def _ensure_portable_llm_on_startup(self) -> None:
        """Auto-start LocalLLM on startup ONLY when configured & enabled (respects user-deactivated state across restarts)."""
        if self._start_hidden:
            return
        root = Path(self.port_dir_v.get().strip() or str(bk.IDE_ROOT))
        slots_snap = [dict(s) for s in (self._llm_slots or [])]
        local_slot = next((s for s in slots_snap if pllm.is_portable_llm_slot(s, root)), None)
        snum = int(local_slot["slot"]) if local_slot else None
        if local_slot is not None and snum is not None:
            user_stopped = (bk.get_app_kv("local_llm_user_stopped", "0", db_path=self._db_path) == "1")
            if (not bool(local_slot.get("enabled", 1))) or user_stopped:
                self._llm_slot_states[int(snum)] = ("red", "Offline (stopped)")
                self._refresh_context_strip()
                self._style_llm_toggle(int(snum))
                return
        if snum is not None and pllm.llama_server_exe(root).is_file():
            self._llm_probe_gen += 1
            self._local_llm_toggle_busy = "starting"
            self._llm_slot_states[int(snum)] = ("amber", "Starting LocalLLM...")
            self._update_thinking_progress({"phase": "local_llm_starting", "message": "LocalLLM Starting..."})
            self._refresh_context_strip()
            self._style_llm_toggle(snum)
            self._log_llm_statuses("startup_local_llm_starting")

        def _worker():
            code, msg = pllm.ensure_portable_llm_running_on_startup(
                slots_snap,
                root,
                wait_ready_sec=240.0,
                on_spawned=lambda: setattr(self, "_started_portable_llm", True),
                stop_event=self._closing_event,
            )
            if code == "started":
                self._started_portable_llm = True
            elif code == "already_running":
                _mf, _sp = pllm.resolve_slot_local_llm_target(local_slot, root) if local_slot else (None, None)
                if pllm.is_managed_portable_llm_running(root, port=_sp):
                    self._started_portable_llm = True
            if not self._closing:
                self._q.put(("portable_llm_startup", (snum, code, msg)))

        threading.Thread(target=_worker, daemon=True).start()

    def _audit_event(self, category: str, action: str, status: str = "ok", details: dict | None = None) -> None:
        """Write a sanitized operational event to the active Logs\\cline_*.log (and mirror to root Logs\\cline_*.log)."""
        if self._start_hidden and self._log_dir is None:
            return
        try:
            eff_dir = self._log_dir if self._log_dir is not None else self._get_cline_logs_dir()
            p_dir = self.topic_dir_var.get().strip() or None
            bk.log_event(
                category, action, status=status, details=details, log_dir=eff_dir,
                project_dir=p_dir,
                task_dir=self._task_dir or None,
            )
            if self._log_dir is None:
                root_logs = IDE_ROOT / "Logs"
                try:
                    if root_logs.resolve() != Path(eff_dir).resolve():
                        bk.log_event(category, action, status=status, details=details, log_dir=root_logs)
                except Exception:
                    pass
        except Exception:
            pass

    def _format_llm_statuses_summary(self) -> str:
        """Return a concise single-line summary of every configured LLM * slot's current status for cline_*.log headers."""
        parts: list[str] = []
        for s in sorted((self._llm_slots or []), key=lambda x: int(x.get("slot") or 99)):
            sn = int(s.get("slot") or 0)
            if sn in self._console_hidden_llm_slots:
                continue
            tier = str(s.get("tier") or "Local").strip()
            name = str(s.get("name") or f"LLM {sn}").strip()
            mdl = str(s.get("model") or "(no model)").strip()
            en = bool(s.get("enabled", 1))
            col, msg = self._llm_slot_states.get(sn, ("gray", "Checking, please wait..." if en else "Disabled"))
            hmode = self._llm_slot_health_mode(sn)
            en_tag = "ON" if en else "OFF"
            parts.append(f"LLM {sn} [{tier}/{en_tag}] {name} ({mdl}): {col.upper()}/{hmode} - {msg}")
        return " | ".join(parts) if parts else "(none configured)"

    def _log_llm_statuses(self, trigger: str, *, prev_states: dict[int, tuple[str, str]] | None = None) -> dict | None:
        """Log sanitized LLM * server status snapshot & transitions to Logs\\cline_*.log (deduplicated; zero poll spam)."""
        if self._start_hidden and self._log_dir is None:
            return None
        slots_snap: list[dict] = []
        sig_items: list[tuple] = []
        changed: list[str] = []
        has_red = False
        has_amber = False
        for s in sorted((self._llm_slots or []), key=lambda x: int(x.get("slot") or 99)):
            sn = int(s.get("slot") or 0)
            if sn in self._console_hidden_llm_slots:
                continue
            name = str(s.get("name") or f"LLM {sn}").strip()
            tier = str(s.get("tier") or "Local").strip()
            mdl = str(s.get("model") or "").strip()
            en = bool(s.get("enabled", 1))
            col, msg = self._llm_slot_states.get(sn, ("gray", "Checking, please wait..." if en else "Disabled"))
            hmode = self._llm_slot_health_mode(sn)
            if col == "red":
                has_red = True
            elif col == "amber":
                has_amber = True
            slots_snap.append({
                "slot": sn, "name": name, "tier": tier, "model": mdl,
                "enabled": en, "health": hmode, "color": col, "status": str(msg or ""),
            })
            sig_items.append((sn, name, mdl, en, hmode, col, str(msg or "")))
            if prev_states is not None:
                p_col, p_msg = prev_states.get(sn, ("none", ""))
                if (p_col, p_msg) != (col, str(msg or "")):
                    changed.append(f"LLM {sn} ({name}): {p_col}({p_msg}) -> {col}({msg})")
        sig = tuple(sig_items)
        if sig == getattr(self, "_last_logged_llm_status_sig", None):
            return None
        self._last_logged_llm_status_sig = sig
        ev_status = "warn" if (has_red or has_amber) else "ok"
        det = {"trigger": str(trigger or "probe"), "slots": slots_snap}
        if changed:
            det["changed"] = changed
        self._audit_event("llm", "llm_status", status=ev_status, details=det)
        return det

    def report_callback_exception(self, exc, val, tb) -> None:  # type: ignore[override]
        """Capture unhandled Tkinter callback exceptions in Logs\\cline_*.log and auto-create an Issue."""
        import traceback as _tb
        tb_txt = "".join(_tb.format_exception(exc, val, tb)).strip()
        try:
            self._auto_record_issue("unhandled_ui_exception", tb_txt or f"{exc.__name__}: {val}")
        except Exception:
            pass
        try:
            super().report_callback_exception(exc, val, tb)
        except Exception:
            pass

    def _on_embedded_cline_console_error(self, error_line: str, log_path: str = "") -> None:
        """Thread-safe callback invoked by EmbeddedClineHost when Cline prints a new TUI error banner."""
        msg = str(error_line or "").strip()
        if not msg:
            return
        try:
            self._q.put(("cline_console_error", (msg, str(log_path or ""))))
        except Exception:
            pass

    def _auto_record_issue(
        self,
        source: str,
        error_message: str,
        *,
        task_title: str = "",
        task_id: int | None = None,
        task_dir: str = "",
        project_dir: str = "",
        extra: dict | None = None,
        force: bool = False,
    ) -> dict | None:
        """Auto-create a deduplicated 'Issue' (Task template) under the parent Project, log it, and mirror to master install root."""
        if getattr(self, "_creating_auto_issue", False):
            return None
        if (not force) and self._start_hidden and self._log_dir is None:
            return None
        clean_msg = str(error_message or "").strip()
        if not clean_msg:
            return None
        pdir = (project_dir or (self.topic_dir_var.get().strip() if hasattr(self, "topic_dir_var") else "") or str(IDE_ROOT)).strip()
        pname = (getattr(self, "_project_name", "") or Path(pdir).name or "Project").strip()
        ptype = (self.platform_var.get().strip() if hasattr(self, "platform_var") else "") or "IT Services"
        act_t = getattr(self, "_active_task_record", None) or {}
        eff_t_title = (task_title or str(act_t.get("title") or "") or getattr(self, "_task_name", "") or "").strip()
        eff_t_id = task_id if task_id is not None else (int(act_t["db_id"]) if act_t.get("db_id") else None)
        eff_t_dir = (task_dir or str(act_t.get("task_dir") or "") or getattr(self, "_task_dir", "") or "").strip()
        # Short 10s burst guard on normalized signature; persistent tolerant deduplication lives in record_auto_issue()
        now_t = time.monotonic()
        dedup_map = getattr(self, "_auto_issue_dedup", None)
        if not isinstance(dedup_map, dict):
            dedup_map = {}
            self._auto_issue_dedup = dedup_map
        nsig = bk.extract_issue_signature(clean_msg, source=source)
        sig = (nsig.source, pdir.lower(), nsig.core_text[:120], tuple(sorted(nsig.codes | nsig.families)))
        if (not force) and (now_t - float(dedup_map.get(sig, -1e9))) < 10.0:
            return None
        dedup_map[sig] = now_t
        self._creating_auto_issue = True
        try:
            eff_ld = self._log_dir if self._log_dir is not None else self._get_cline_logs_dir()
            ws_info = self._resolve_scoped_workspace_info() if hasattr(self, "_resolve_scoped_workspace_info") else {}
            res = bk.record_auto_issue(
                project_dir=pdir,
                error_message=clean_msg,
                source=source,
                project_name=pname,
                project_type=ptype,
                trigger_task_title=eff_t_title,
                trigger_task_id=eff_t_id,
                trigger_task_dir=eff_t_dir,
                workspace=(ws_info.get("ws") if isinstance(ws_info, dict) else None),
                llm_info=(self._format_active_llm_summary() if hasattr(self, "_format_active_llm_summary") else ""),
                extra_details=extra,
                db_path=self._db_path,
                log_dir=eff_ld,
                mirror_to_admin_root=(self._db_path is None),
            )
            if isinstance(res, dict) and res.get("ok"):
                try:
                    if hasattr(self, "activity_var"):
                        if res.get("is_duplicate"):
                            occ_n = int(res.get("occurrence_count") or 2)
                            self.activity_var.set(f"Existing Issue recurred ({occ_n}x): {str(res.get('title') or '')[:82]}")
                        else:
                            self.activity_var.set(f"Auto-Issue created: {str(res.get('title') or '')[:95]}")
                    gf = getattr(self, "_cline_gate_frame", None)
                    if gf is not None and gf.winfo_exists() and hasattr(gf, "_reload_hierarchy_tree"):
                        gf._reload_hierarchy_tree()
                except Exception:
                    pass
            return res
        except Exception:
            return None
        finally:
            self._creating_auto_issue = False

    def _active_project_db_id(self) -> int | None:
        pdir = self.topic_dir_var.get().strip()
        if not pdir:
            return None
        try:
            rows = bk.query_projects_db(db_path=self._db_path)
            pnorm = self._norm_path(pdir)
            for pr in rows:
                if self._norm_path(pr.get("folder_path", "")) == pnorm:
                    return int(pr["id"])
        except Exception:
            pass
        return None

    def _active_task_db_id(self) -> int | None:
        tdir = self._task_dir
        if not tdir:
            return None
        try:
            rows = bk.query_projects_db(db_path=self._db_path)
            tnorm = self._norm_path(tdir)
            for pr in rows:
                for t in pr.get("tasks") or []:
                    if self._norm_path(t.get("task_dir", "")) == tnorm:
                        return int(t["id"])
        except Exception:
            pass
        return None


    def _record_dev_event(self, *args, **kwargs) -> None:
        pass

    def _refresh_projects_tree(self, *args, **kwargs) -> None:
        pass

    def report_callback_exception(self, exc, val, tb) -> None:
        try:
            bk.log_error(
                "tk_callback", val, log_dir=self._log_dir,
                project_dir=self.topic_dir_var.get().strip() or None,
                task_dir=self._task_dir or None,
            )
        except Exception:
            pass
        super().report_callback_exception(exc, val, tb)

    def _check_ui_heartbeat(self) -> None:
        self._hb_job = None
        if getattr(self, "_closing", False):
            return
        now = os.times().elapsed if hasattr(os, "times") else 0.0
        if self._hb_last and (now - self._hb_last) > 2.7:
            self._audit_event("system", "ui_stall_detected", "warn", {"gap_sec": round(now - self._hb_last, 2)})
        self._hb_last = now
        try:
            self._hb_job = self.after(1500, self._check_ui_heartbeat)
        except tk.TclError:
            pass

    def _prompt_local_llm_shutdown_on_close(self, *, ask_fn=None) -> str:
        """If managed LocalLLM is running (started this session or already running), ask before closing."""
        root = Path(self.port_dir_v.get().strip() or str(bk.IDE_ROOT))
        local_slot = next((s for s in (self._llm_slots or []) if pllm.is_portable_llm_slot(s, root)), None)
        _model_fname, slot_port = pllm.resolve_slot_local_llm_target(local_slot, root) if local_slot else (None, None)
        manifest = pllm.load_manifest(root)
        port = int(slot_port or manifest.get("port") or pllm.DEFAULT_PORT)
        started_here = bool(self._started_portable_llm)
        managed_up = bool(pllm.is_managed_portable_llm_running(root, port=port))
        if (not started_here) and (not managed_up):
            return "not_started_by_app"
        is_up = managed_up or pllm.is_portable_llm_running(root, port=port) or pllm.is_portable_llm_process_alive(root)
        if not is_up:
            self._started_portable_llm = False
            return "already_stopped"
        if self._start_hidden and ask_fn is None:
            return "skipped_hidden"
        model_lbl = str((local_slot or {}).get("model") or manifest.get("active_alias") or "LocalLLM")
        lead_line = (
            f"LocalLLM ({model_lbl} on port {port}) was started by AI Primer Agent and is currently running.\n\n"
            if started_here
            else f"LocalLLM ({model_lbl} on port {port}) is currently running.\n\n"
        )
        prompt_txt = (
            lead_line
            + "Do you want to shut down the LocalLLM server before closing the application?\n\n"
            + "• Click Yes to stop LocalLLM and close.\n"
            + "• Click No to leave LocalLLM running in the background and close."
        )
        if ask_fn is None:
            try:
                self.lift()
                self.focus_force()
            except Exception:
                pass
        confirm = ask_fn if ask_fn is not None else (
            lambda title, body: messagebox.askyesno(title, body, parent=self)
        )
        shut_down = False
        try:
            shut_down = bool(confirm("Shut Down LocalLLM Server?", prompt_txt))
        except Exception:
            shut_down = False
        if shut_down:
            stopped_ok = False
            try:
                stopped_ok = bool(pllm.stop_portable_llm(root, port=port))
                if not stopped_ok:
                    stopped_ok = bool(inst.stop_server({"id": "portable_llm"}, root))
            except Exception:
                stopped_ok = False
            self._started_portable_llm = False
            self._audit_event(
                "llm", "shutdown_local_llm", "ok" if stopped_ok else "warn",
                {"port": port, "decision": "yes", "stopped": bool(stopped_ok)},
            )
            return "stopped"
        self._audit_event("llm", "shutdown_local_llm", "ok", {"port": port, "decision": "no_keep_running"})
        return "kept_running"

    def _on_close(self) -> None:
        if getattr(self, "_closing", False):
            return
        if not self._start_hidden and not self._confirm_discard_dirty_task("closing the Hub"):
            return
        self._closing = True
        try:
            self._closing_event.set()
        except Exception:
            pass
        try:
            if hasattr(self, "_sync_composer_llm_readiness"):
                self._sync_composer_llm_readiness()
            self.update_idletasks()
        except Exception:
            pass
        try:
            for _tok, _dismiss in list((getattr(self, "_active_modal_dialogs", None) or {}).items()):
                try:
                    _dismiss()
                except Exception:
                    pass
        except Exception:
            pass
        try:
            for job_attr in (
                "_thinking_pulse_job",
                "_llm_health_poll_job",
                "_poll_queue_job",
                "_session_sync_job",
                "_hb_job",
                "_app_update_job",
                "_hover_after",
                "_snap_after",
            ):
                job_id = getattr(self, job_attr, None)
                if job_id is not None:
                    try:
                        self.after_cancel(job_id)
                    except Exception:
                        pass
                    setattr(self, job_attr, None)
            for emb_attr in ("cline_embed", "workspace_embed"):
                emb = getattr(self, emb_attr, None)
                if emb is not None:
                    try:
                        emb.stop()
                    except Exception:
                        pass
            if hasattr(self, "chat_ui_panel") and self.chat_ui_panel is not None:
                try:
                    self.chat_ui_panel.stop_stream()
                    import customtkinter as _ctk
                    _ctk.ScalingTracker.remove_window(self)
                    self.chat_ui_panel.destroy()
                except Exception:
                    pass
            try:
                self.save_cline_session_prefs()
            except Exception:
                pass
            try:
                self._snapshot_active_task_cline_session()
            except Exception:
                pass
            if not self._start_hidden:
                try:
                    self._prompt_local_llm_shutdown_on_close()
                except Exception as ex:
                    try:
                        bk.log_error("close_local_llm_prompt", ex, log_dir=self._log_dir)
                    except Exception:
                        pass
            for proc_attr in ("_chat_proc", "_test_proc"):
                proc = getattr(self, proc_attr, None)
                if proc is not None and proc.poll() is None:
                    try:
                        proc.terminate()
                        proc.wait(timeout=1.5)
                    except Exception:
                        try:
                            proc.kill()
                            proc.wait(timeout=1.0)
                        except Exception:
                            pass
                    setattr(self, proc_attr, None)
            if not self._start_hidden:
                try:
                    self._audit_event("system", "shutdown", "ok")
                except Exception:
                    pass
                try:
                    bk.stop_auto_router()
                except Exception:
                    pass
                try:
                    bk.stop_gemini_relay()
                except Exception:
                    pass
            # Release handles & prune session/stale temp folders before PyInstaller removes active _MEI*
            try:
                if IDE_ROOT.is_dir():
                    os.chdir(str(IDE_ROOT))
            except Exception:
                pass
            try:
                _hp.cleanup_temp_artifacts(include_stale_mei=True)
            except Exception:
                pass
            try:
                import gc
                gc.collect()
            except Exception:
                pass
        finally:
            try:
                self.quit()
            except Exception:
                pass
            try:
                self.destroy()
            except Exception:
                pass

    def destroy(self) -> None:
        """Detach CustomTkinter ScalingTracker, tear down chat_ui_panel first, and cancel leftover after-callbacks."""
        try:
            import customtkinter as _ctk
            _ctk.ScalingTracker.remove_window(self)
            _ctk.ScalingTracker.window_dpi_scaling_dict.clear()
            _ctk.ScalingTracker.window_widgets_dict.clear()
            _ctk.ScalingTracker.update_loop_running = False
        except Exception:
            pass
        panel = getattr(self, "chat_ui_panel", None)
        if panel is not None:
            self.chat_ui_panel = None
            if hasattr(panel, "stop_stream"):
                try:
                    panel.stop_stream()
                except Exception:
                    pass
            try:
                if panel.winfo_exists():
                    panel.destroy()
            except Exception:
                pass
        try:
            for aid in list(self.tk.call("after", "info") or ()):
                try:
                    info = self.tk.call("after", "info", aid)
                    if info and any(k in str(info) for k in ("check_dpi_scaling", "check_if_scrollbars_needed")):
                        self.after_cancel(aid)
                except Exception:
                    pass
        except Exception:
            pass
        super().destroy()

    def _bind_hover(self, widget: tk.Widget, text: str) -> tk.Widget:
        """Display a plain-English description in the form help bar when hovering any button."""
        already_bound = widget in self._hover_tips
        self._hover_tips[widget] = text
        if not already_bound:
            widget.bind("<Enter>", lambda _e=None, w=widget: self.help_var.set(self._hover_tips.get(w, self._default_help)), add="+")
            widget.bind("<Leave>", lambda _e=None: self.help_var.set(self._default_help), add="+")
        return widget

    def _apply_monochrome_theme(self) -> None:
        """Apply strict pure greyscale (R == G == B) palette using 'clam' ttk theme (zero OS color tinting)."""
        self.configure(bg=UI_BG)
        self.option_add("*Background", UI_BG)
        self.option_add("*Foreground", "#000000")
        style = ttk.Style(self)
        try:
            if "clam" in style.theme_names():
                style.theme_use("clam")
        except tk.TclError:
            pass
        for elem in (
            ".", "TFrame", "TLabelframe", "TLabelframe.Label", "TLabel",
            "TCheckbutton", "TRadiobutton", "TMenubutton", "TPanedwindow",
        ):
            try:
                style.configure(elem, background=UI_BG, foreground="#000000")
            except tk.TclError:
                pass
        try:
            style.configure("TLabelframe", bordercolor="#cccccc", lightcolor="#e6e6e6", darkcolor="#cccccc")
            style.configure("TEntry", fieldbackground=UI_CARD_BG, foreground="#000000", bordercolor="#bfbfbf")
            style.map("TEntry", fieldbackground=[("readonly", UI_CARD_BG), ("disabled", BTN_DIS_BG)], foreground=[("readonly", "#000000"), ("disabled", BTN_DIS_FG)])
            style.configure("TCombobox", fieldbackground=UI_CARD_BG, background=UI_HDR_BG, foreground="#000000", bordercolor="#bfbfbf", arrowcolor="#000000")
            style.map("TCombobox", fieldbackground=[("readonly", UI_CARD_BG), ("disabled", BTN_DIS_BG)], background=[("active", BTN_EN_ACT)], foreground=[("readonly", "#000000"), ("disabled", BTN_DIS_FG)])
            style.configure("Treeview", background=UI_CARD_BG, fieldbackground=UI_CARD_BG, foreground="#000000", bordercolor="#cccccc")
            style.map("Treeview", background=[("selected", "#d9d9d9")], foreground=[("selected", "#000000")])
            style.configure("Treeview.Heading", background=UI_HDR_BG, foreground="#000000", font=("Segoe UI", 9, "bold"), bordercolor="#cccccc")
            style.map("Treeview.Heading", background=[("active", BTN_EN_ACT)])
            style.configure("TButton", background=BTN_EN_BG, foreground="#000000", bordercolor="#bdbdbd")
            style.map("TButton", background=[("active", BTN_EN_ACT), ("disabled", BTN_DIS_BG)], foreground=[("disabled", BTN_DIS_FG)])
            style.configure("TScrollbar", background=UI_HDR_BG, troughcolor=UI_BG, bordercolor="#cccccc", arrowcolor="#000000")
            style.map("TCheckbutton", background=[("active", UI_BG)])
            style.map("TRadiobutton", background=[("active", UI_BG)])
        except tk.TclError:
            pass

    def _px(self, n: int) -> int:
        return int(round(n * self._dpi_scale))

    def _apply_min_geometry(self) -> None:
        """Compute minimum & startup geometry (>=60% screen W & H in screen aspect ratio up to 16:9 / 3:2)."""
        self.update_idletasks()
        wa_l, wa_t, wa_w, wa_h = bk.get_work_area()
        scr_w = int(self.winfo_screenwidth() or wa_w)
        scr_h = int(self.winfo_screenheight() or wa_h)
        req_ws = [self._console_tab.winfo_reqwidth()] if hasattr(self, "_console_tab") else [920]
        req_hs = [self._console_tab.winfo_reqheight()] if hasattr(self, "_console_tab") else [720]
        chrome_w = self._px(36)
        chrome_h = self._px(72)
        min_w = min(wa_w - self._px(32), max(self._px(960), max(req_ws, default=920) + chrome_w))
        min_h = min(wa_h - self._px(32), max(self._px(780), min(max(req_hs, default=720) + chrome_h, wa_h - self._px(60))))
        init_w, init_h, min_w, min_h = compute_startup_window_size(
            scr_w, scr_h, wa_w, wa_h, min_w, min_h, pad=self._px(40),
        )
        pos_x = wa_l + max(0, (wa_w - init_w) // 2)
        pos_y = wa_t + max(0, (wa_h - init_h) // 2)
        self._init_size = (init_w, init_h)
        self.minsize(min_w, min_h)
        self.geometry(f"{init_w}x{init_h}+{pos_x}+{pos_y}")

    def _set_btn_state(
        self,
        btn: tk.Button,
        state: str,
        bg: str | None = None,
        fg: str | None = None,
        tip: str | None = None,
    ) -> None:
        """Apply unmistakable enabled vs disabled styling (distinct background + flat relief when disabled)."""
        if state == "disabled":
            dbg = bg or BTN_DIS_BG
            dfg = fg or BTN_DIS_FG
            sig = ("disabled", dbg, dfg)
            if getattr(btn, "_last_btn_style", None) != sig:
                btn._last_btn_style = sig  # type: ignore[attr-defined]
                btn.configure(
                    state="disabled", bg=dbg, fg=dfg, disabledforeground=dfg,
                    relief="flat", cursor="arrow",
                )
        else:
            ebg = bg or BTN_EN_BG
            efg = fg or BTN_EN_FG
            sig = ("normal", ebg, efg)
            if getattr(btn, "_last_btn_style", None) != sig:
                btn._last_btn_style = sig  # type: ignore[attr-defined]
                btn.configure(
                    state="normal", bg=ebg, fg=efg, disabledforeground=BTN_DIS_FG,
                    relief="raised", cursor="hand2",
                )
        if tip is not None:
            self._hover_tips[btn] = tip

    def _make_sq_btn(
        self,
        parent,
        text: str,
        command,
        tip: str,
        size: int = 60,
        fill_y: bool = False,
        bg: str = BTN_EN_BG,
        fg: str = BTN_EN_FG,
        activebg: str = BTN_EN_ACT,
        activefg: str = BTN_EN_FG,
        state: str = "normal",
    ) -> tuple[tk.Frame, tk.Button]:
        """Create a DPI-scaled 3:2 (width:height) action button wrapped in a fixed pixel frame."""
        bh = max(22, int(round(self._px(size) * 0.80)))
        bw = int(round(bh * 1.5))
        wrap = tk.Frame(parent, width=bw, height=bh, bg=UI_BG)
        wrap.pack_propagate(False)
        eff_bg = BTN_DIS_BG if (state == "disabled" and bg == BTN_EN_BG) else bg
        eff_fg = BTN_DIS_FG if (state == "disabled" and fg == BTN_EN_FG) else fg
        eff_rel = "flat" if state == "disabled" else "raised"
        eff_cur = "arrow" if state == "disabled" else "hand2"
        btn = tk.Button(
            wrap, text=text, command=command,
            font=("Segoe UI", 8, "bold"), relief=eff_rel, bd=1, cursor=eff_cur,
            bg=eff_bg, fg=eff_fg, activebackground=activebg, activeforeground=activefg,
            disabledforeground=eff_fg, state=state, justify="center", wraplength=max(26, bw - 8),
        )
        btn.pack(fill="both", expand=True)
        self._bind_hover(btn, tip)
        return wrap, btn

    def _make_inline_btn(
        self,
        parent,
        text: str,
        command,
        tip: str,
        width: int = 54,
        height: int = 22,
        state: str = "normal",
    ) -> tuple[tk.Frame, tk.Button]:
        """Create a compact DPI-scaled horizontal button (width > height) that always fits its full caption."""
        if not hasattr(self, "_inline_btn_font"):
            self._inline_btn_font = tkfont.Font(root=self, family="Segoe UI", size=8, weight="bold")
        eff_w = max(self._px(width), self._inline_btn_font.measure(text) + self._px(16))
        eff_h = max(self._px(height), self._inline_btn_font.metrics("linespace") + self._px(6))
        wrap = tk.Frame(parent, width=eff_w, height=eff_h, bg=UI_BG)
        wrap.pack_propagate(False)
        eff_bg = BTN_DIS_BG if state == "disabled" else BTN_EN_BG
        eff_fg = BTN_DIS_FG if state == "disabled" else BTN_EN_FG
        btn = tk.Button(
            wrap, text=text, command=command,
            font=self._inline_btn_font, relief=("flat" if state == "disabled" else "raised"), bd=1,
            cursor=("arrow" if state == "disabled" else "hand2"),
            bg=eff_bg, fg=eff_fg, activebackground=BTN_EN_ACT, activeforeground="#000000",
            disabledforeground=BTN_DIS_FG, state=state,
        )
        btn.pack(fill="both", expand=True)
        self._bind_hover(btn, tip)
        return wrap, btn

    def _build_help_bar(self) -> None:
        bar = tk.Frame(self, bg=UI_BAR_BG, bd=1, relief="sunken", padx=8, pady=3)
        bar.pack(fill="x", side="bottom", padx=8, pady=(0, 6))
        self.app_update_badge_lbl = tk.Label(
            bar, text=f"v{app_upd.APP_VERSION}", bg=UI_BAR_BG, fg="#4b5563",
            font=("Segoe UI", 8, "bold"), cursor="hand2", padx=6, pady=0,
            highlightthickness=0, highlightbackground="#93c5fd",
        )
        self.app_update_badge_lbl.pack(side="right", padx=(8, 0))
        self.app_update_badge_lbl.bind("<Button-1>", self._on_app_update_badge_click)
        self._bind_hover(
            self.app_update_badge_lbl,
            f"AI Primer Agent v{app_upd.APP_VERSION} — Click to check GitHub for updates.",
        )
        tk.Label(bar, text="Help:", bg=UI_BAR_BG, fg="#000000", font=("Segoe UI", 8, "bold")).pack(side="left")
        tk.Label(bar, textvariable=self.help_var, bg=UI_BAR_BG, fg="#000000",
                 font=("Segoe UI", 8), anchor="w").pack(side="left", fill="x", expand=True, padx=(6, 0))

    def _build_console_tab(self) -> None:
        tab = ttk.Frame(self._main_host, padding=4)
        tab.pack(fill="both", expand=True)
        self._console_tab = tab
        installed_agents = bk.get_installed_agents() or ["(None Installed)"]
        self.agent_var = tk.StringVar(value=installed_agents[0])
        self._top_panels_hidden: bool = False
        self._saved_top_heights: tuple[int, int] = (self._px(48), self._px(138))
        self._drag_sash_idx: int | None = None
        self._act_fixed_h: int = self._px(50)
        self._console_active_inline: tk.Widget | None = None
        self._active_skills: list[dict] = []

        # Row 1 (always visible above Active Workspace): LLM + Web Search + Uniform Action Buttons
        llm_bar = ttk.Frame(tab)
        llm_bar.pack(fill="x", pady=(0, 3))

        if not hasattr(self, "_inline_btn_font"):
            self._inline_btn_font = tkfont.Font(root=self, family="Segoe UI", size=8, weight="bold")
        _row_caps = ("New Project", "Open Project", "Open in Cline", "Project Explorer", "New Task", "Verify Plan (LLM 3)")
        _uni_w = max(self._px(110), max(self._inline_btn_font.measure(c) for c in _row_caps) + self._px(18))
        _uni_h = max(self._px(28), self._inline_btn_font.metrics("linespace") + self._px(10))
        self._console_btn_size = (_uni_w, _uni_h)

        def _make_uniform_console_btn(parent, label: str, cmd, tip: str, *, state: str = "normal") -> tuple[tk.Frame, tk.Button]:
            wrap = tk.Frame(parent, width=_uni_w, height=_uni_h, bg=UI_BG)
            wrap.pack_propagate(False)
            eff_bg = BTN_DIS_BG if state == "disabled" else BTN_EN_BG
            eff_fg = BTN_DIS_FG if state == "disabled" else BTN_EN_FG
            btn = tk.Button(
                wrap, text=label, command=cmd,
                font=self._inline_btn_font, relief=("flat" if state == "disabled" else "raised"), bd=1,
                cursor=("arrow" if state == "disabled" else "hand2"),
                bg=eff_bg, fg=eff_fg, activebackground=BTN_EN_ACT, activeforeground=BTN_EN_FG,
                disabledforeground=BTN_DIS_FG, state=state,
            )
            btn.pack(fill="both", expand=True)
            self._bind_hover(btn, tip)
            return wrap, btn

        self.console_right_btns = ttk.Frame(llm_bar)
        self.console_right_btns.pack(side="right", anchor="center", padx=(8, 0))
        self.console_toolbar_btns: list[tk.Button] = []

        self._new_project_wrap, self.new_project_btn = _make_uniform_console_btn(
            self.console_right_btns, "New Project", self._new_project_dialog,
            "Start a streamlined New Project or Standalone Application setup with automatic folder scan & Cline onboarding.",
        )
        self._new_project_wrap.pack(side="left", anchor="center", padx=(4, 0))
        self.console_toolbar_btns.append(self.new_project_btn)

        self._open_close_wrap, self.open_close_project_btn = _make_uniform_console_btn(
            self.console_right_btns, "Open Project", self._open_project_dialog,
            "Select a folder: auto-loads an existing Project or opens the New Project & Workspace setup form.",
        )
        self._open_close_wrap.pack(side="left", anchor="center", padx=(4, 0))
        self.open_project_btn = self.open_close_project_btn
        self.console_toolbar_btns.append(self.open_close_project_btn)

        self._launch_cline_wrap, self.launch_cline_btn = _make_uniform_console_btn(
            self.console_right_btns, "Project Explorer", self._open_cline_from_console_btn,
            "Open Project Explorer to inspect or configure Workspace, Project, Tasks, and Errors/Enhancements.",
            state="normal",
        )
        self._launch_cline_wrap.pack(side="left", anchor="center", padx=(4, 0))
        self.console_setup_btn = self.launch_cline_btn
        self.console_toolbar_btns.append(self.launch_cline_btn)

        self._new_task_wrap, self.console_new_task_btn = _make_uniform_console_btn(
            self.console_right_btns, "New Task", self._new_task_dialog,
            "Create a new Task and optionally add extra Project Types (auto-supplements Cline skills, tools & rules).",
        )
        self.new_task_btn = self.console_new_task_btn
        self.console_playbook_btn = self.console_new_task_btn
        self.console_toolbar_btns.append(self.console_new_task_btn)
        self._clear_history_wrap = None

        left_ctrl = ttk.Frame(llm_bar)
        left_ctrl.pack(side="left", fill="x", expand=True, anchor="center", pady=2)
        ttk.Label(left_ctrl, text="LLM:", font=("Segoe UI", 9, "bold")).pack(side="left")
        self.llm_choice_var = tk.StringVar(value="Auto Select")
        self.llm_cb = ttk.Menubutton(left_ctrl, textvariable=self.llm_choice_var, width=18)
        self.llm_menu = tk.Menu(self.llm_cb, tearoff=False)
        self.llm_cb.configure(menu=self.llm_menu)
        self.llm_cb.pack(side="left", padx=(4, 10))
        self._bind_hover(self.llm_cb, "Select 'Auto Select' or pick specific AI models.")

        self.web_var = tk.BooleanVar(value=True)
        self.web_search_lbl = ttk.Label(left_ctrl, text="Web Search:", font=("Segoe UI", 9, "bold"), cursor="hand2")
        self.web_search_lbl.pack(side="left")
        self.web_search_switch = ToggleSwitch(
            left_ctrl, variable=self.web_var, command=self._toggle_web_search,
            width=self._px(38), height=self._px(20),
        )
        self.web_search_switch.pack(side="left", padx=(4, 0))
        self.web_search_lbl.bind("<Button-1>", lambda _e: self.web_search_switch._on_click())
        self._bind_hover(self.web_search_lbl, "Toggle internet Web Search On or Off.")
        self._bind_hover(self.web_search_switch, "Toggle internet Web Search On or Off.")

        # Show Thinking toggle right next to Web Search (default On = show full detailed thinking; Off = hide verbose reasoning while keeping Thinking... progress)
        self.show_thinking_var = tk.BooleanVar(value=bk.get_show_thinking_enabled(db_path=self._db_path))
        self.show_thinking_lbl = ttk.Label(left_ctrl, text="Show Thinking:", font=("Segoe UI", 9, "bold"), cursor="hand2")
        self.show_thinking_lbl.pack(side="left", padx=(12, 0))
        self.show_thinking_switch = ToggleSwitch(
            left_ctrl, variable=self.show_thinking_var, command=self._toggle_show_thinking,
            width=self._px(38), height=self._px(20),
        )
        self.show_thinking_switch.pack(side="left", padx=(4, 0))
        self.show_thinking_lbl.bind("<Button-1>", lambda _e: self.show_thinking_switch._on_click())
        think_tip = "On (default): show Cline's full detailed thinking. Off: hide detailed thinking blocks while keeping a live pulsing Thinking... progress indicator."
        self._bind_hover(self.show_thinking_lbl, think_tip)
        self._bind_hover(self.show_thinking_switch, think_tip)

        # Cline Plan / Act slider switch right next to Show Thinking (Left=Plan green default on startup, Right=Act amber; synced to global-settings.json)
        _, disk_mt = bk.read_cline_global_mode()
        self._cline_mode_file_mtime = disk_mt
        init_mode = "Plan"
        self._syncing_cline_mode = False
        self.mode_var = tk.StringVar(value=init_mode)
        self.cline_mode_act_var = tk.BooleanVar(value=False)
        self.cline_mode_plan_lbl = tk.Label(
            left_ctrl, text="Plan", width=4, anchor="e", bg=UI_BG, fg="#1e7a46",
            font=("Segoe UI", 9, "bold"), cursor="hand2",
        )
        self.cline_mode_plan_lbl.pack(side="left", padx=(14, 0))
        self.cline_mode_switch = ToggleSwitch(
            left_ctrl, variable=self.cline_mode_act_var, command=self._toggle_cline_mode,
            width=self._px(38), height=self._px(20),
            on_color="#d97706", off_color="#1e7a46",
        )
        self.cline_mode_switch.pack(side="left", padx=(4, 4))
        self.cline_mode_act_lbl = tk.Label(
            left_ctrl, text="Act", width=3, anchor="w", bg=UI_BG, fg=BRAG_STATUS_FG["amber"],
            font=("Segoe UI", 9, "bold"), cursor="hand2",
        )
        self.cline_mode_act_lbl.pack(side="left")
        self.cline_mode_plan_lbl.bind("<Button-1>", lambda _e: self._set_cline_mode("Plan", send_key=True))
        self.cline_mode_act_lbl.bind("<Button-1>", lambda _e: self._set_cline_mode("Act", send_key=True))
        self._verify_plan_wrap, self.verify_plan_cloud_btn = _make_uniform_console_btn(
            left_ctrl,
            "Verify Plan",
            self._verify_plan_with_cloud,
            "Send the latest Plan-mode outline to the best available Cloud LLM (or largest available LAN LLM) for verification before approving Act mode.",
            state="disabled",
        )
        self._verify_plan_wrap.pack(side="left", anchor="center", padx=(10, 0))
        self.mode_var.trace_add("write", lambda *_a: self._on_mode_var_changed())
        self._sync_cline_mode_labels()
        self._sync_verify_plan_btn()
        mode_tip = (
            "Toggle Cline mode between Plan (read-only analysis & planning) and Act (execute edits & commands). "
            "Syncs live with the embedded Cline terminal (Tab) and persists across sessions."
        )
        self._bind_hover(self.cline_mode_plan_lbl, mode_tip)
        self._bind_hover(self.cline_mode_switch, mode_tip)
        self._bind_hover(self.cline_mode_act_lbl, mode_tip)

        self.thinking_progress_var = tk.StringVar(value="")
        self.thinking_progress_lbl = tk.Label(
            left_ctrl, textvariable=self.thinking_progress_var,
            bg=UI_BG, fg="#0c2d57", font=("Segoe UI", 10, "bold"), anchor="w", padx=8, pady=1,
        )
        self.thinking_progress_lbl.pack(side="left", padx=(10, 0))
        self._bind_hover(self.thinking_progress_lbl, "Live AI reasoning progress indicator (pulsing deep navy/royal blue while Cline is thinking).")

        # Hidden-by-default single-line GitHub Update notification banner (shown only when a newer build is detected)
        self._update_banner_bar = tk.Frame(tab, bg=UI_HDR_BG, bd=1, relief="groove", padx=8, pady=3)
        self._update_banner_var = tk.StringVar(value="")
        tk.Label(
            self._update_banner_bar, text="Update Available:", bg=UI_HDR_BG, fg="#1d4ed8",
            font=("Segoe UI", 9, "bold"), anchor="w",
        ).pack(side="left")
        self._update_banner_later_btn = tk.Button(
            self._update_banner_bar, text="Later", command=self._dismiss_app_update_banner,
            font=("Segoe UI", 8, "bold"), relief="raised", bd=1, cursor="hand2",
            bg=BTN_EN_BG, fg=BTN_EN_FG, activebackground=BTN_EN_ACT, padx=8, pady=0,
        )
        self._update_banner_later_btn.pack(side="right", padx=(4, 0))
        self._bind_hover(self._update_banner_later_btn, "Dismiss this notice for now (still accessible from the bottom-right Update badge).")
        self._update_banner_gh_btn = tk.Button(
            self._update_banner_bar, text="GitHub",
            command=lambda: webbrowser.open(str((self._latest_update_info or {}).get("release_url") or app_upd.GITHUB_REPO_URL)),
            font=("Segoe UI", 8, "bold"), relief="raised", bd=1, cursor="hand2",
            bg=BTN_EN_BG, fg=BTN_EN_FG, activebackground=BTN_EN_ACT, padx=8, pady=0,
        )
        self._update_banner_gh_btn.pack(side="right", padx=(4, 0))
        self._bind_hover(self._update_banner_gh_btn, f"Open {app_upd.GITHUB_REPO_URL} in your browser.")
        self._update_banner_upgrade_btn = tk.Button(
            self._update_banner_bar, text="Upgrade Now", command=lambda: self.open_app_update_dialog(),
            font=("Segoe UI", 8, "bold"), relief="raised", bd=1, cursor="hand2",
            bg=BTN_EN_BG, fg=BTN_EN_FG, activebackground=BTN_EN_ACT, padx=8, pady=0,
        )
        self._update_banner_upgrade_btn.pack(side="right", padx=(8, 0))
        self._bind_hover(self._update_banner_upgrade_btn, "Download, verify, and upgrade to the latest AI Primer Agent from GitHub.")
        tk.Label(
            self._update_banner_bar, textvariable=self._update_banner_var, bg=UI_HDR_BG, fg="#000000",
            font=("Segoe UI", 9), anchor="w", padx=6,
        ).pack(side="left", fill="x", expand=True)

        # Inline overlay host inside Console parent panel (zero floating forms)
        self._console_inline_host = ttk.Frame(tab)

        # Vertical splitter (Active Workspace, Embedded Cline)
        self.console_paned = tk.PanedWindow(tab, orient="vertical", sashwidth=6, sashrelief="raised", bg=UI_SASH_BG)
        self.console_paned.pack(fill="both", expand=True)

        # Compatibility container (kept unmounted)
        self.console_top_panel = ttk.Frame(tab)
        self.wp_bar = ttk.Frame(self.console_top_panel)

        # Pane 0: Full-width collapsible Active Project header (full project details; LLMs-only list below)
        self.ctx_box = ttk.Frame(self.console_paned, relief="groove", borderwidth=1)
        ctx_box = self.ctx_box
        ctx_hdr_bar = tk.Frame(ctx_box, bg=UI_HDR_BG, bd=1, relief="groove")
        ctx_hdr_bar.pack(fill="x")
        self.ctx_hdr = tk.Label(
            ctx_hdr_bar,
            text="Active Project",
            bg=UI_HDR_BG, fg="#000000", font=("Segoe UI", 9, "bold"), anchor="w", padx=8, pady=2,
        )
        self.ctx_hdr.pack(side="left")
        self.ctx_status_lbl = tk.Label(
            ctx_hdr_bar, text="Green", bg=UI_HDR_BG, fg=BRAG_STATUS_FG["green"],
            font=("Segoe UI", 9, "bold"), anchor="w", padx=6, pady=2,
        )
        self.ctx_status_lbl.pack(side="left")
        # Pack right-side header controls BEFORE expanding project details so buttons never clip
        ctx_hdr_r = tk.Frame(ctx_hdr_bar, bg=UI_HDR_BG)
        ctx_hdr_r.pack(side="right", padx=6, pady=1)
        self._active_task_record: dict | None = None
        self._active_task_started_at: str = ""
        self._active_project_website_url: str = ""
        self.ctx_more_lbl = tk.Label(
            ctx_hdr_r, text="", bg=UI_HDR_BG, fg="#000000", font=("Segoe UI", 8, "bold"),
            padx=4, pady=1, anchor="e",
        )
        self._ctx_more_shown: bool | None = None
        self.ctx_more_lbl.pack(side="left", padx=(0, 4))
        self.ctx_more_lbl.bind("<Button-1>", self._on_ctx_more_click)
        self._bind_hover(self.ctx_more_lbl, "More items are hidden below — scroll or click to view.")

        # Inline Active Project details bar: <Name> [<Type>] | <Folder> [Browse] | <Hostname (IP)> [| <URL> [Browse]] [| Task: ...]
        self.ctx_info_bar = tk.Frame(ctx_hdr_bar, bg=UI_HDR_BG)
        self.ctx_info_bar.pack(side="left", fill="x", expand=True)
        self.ctx_proj_info_var = tk.StringVar(value="|  (No Project)")
        self.ctx_proj_info_lbl = tk.Label(
            self.ctx_info_bar, textvariable=self.ctx_proj_info_var, bg=UI_HDR_BG, fg="#1f2937",
            font=("Segoe UI", 9), anchor="w", padx=4, pady=2,
        )
        self.ctx_proj_info_lbl.pack(side="left")
        self._project_browse_btn = tk.Button(
            self.ctx_info_bar, text="Browse", command=self._browse_project_folder,
            font=("Segoe UI", 8, "bold"), relief="raised", bd=1, cursor="hand2",
            bg="#e6e6e6", fg="#000000", activebackground="#d6d6d6", activeforeground="#000000",
            padx=6, pady=0,
        )
        self._project_browse_btn.pack(side="left", padx=(2, 4), pady=1)
        self._bind_hover(self._project_browse_btn, "Browse or change the active Project root folder.")
        self.ctx_host_info_var = tk.StringVar(value="|  localhost (127.0.0.1)")
        self.ctx_host_info_lbl = tk.Label(
            self.ctx_info_bar, textvariable=self.ctx_host_info_var, bg=UI_HDR_BG, fg="#1f2937",
            font=("Segoe UI", 9), anchor="w", padx=2, pady=2,
        )
        self.ctx_host_info_lbl.pack(side="left")
        self.ctx_url_sep_lbl = tk.Label(
            self.ctx_info_bar, text="|", bg=UI_HDR_BG, fg="#1f2937",
            font=("Segoe UI", 9), anchor="w", padx=4, pady=2,
        )
        self.ctx_url_var = tk.StringVar(value="")
        self.ctx_url_lbl = tk.Label(
            self.ctx_info_bar, textvariable=self.ctx_url_var, bg=UI_HDR_BG, fg="#1d4ed8",
            font=("Segoe UI", 9, "underline"), anchor="w", padx=2, pady=2, cursor="hand2",
        )
        self.ctx_url_lbl.bind("<Button-1>", lambda _e: self._browse_project_website_url())
        self._project_url_browse_btn = tk.Button(
            self.ctx_info_bar, text="Browse", command=self._browse_project_website_url,
            font=("Segoe UI", 8, "bold"), relief="raised", bd=1, cursor="hand2",
            bg="#e8f0fe", fg="#1d4ed8", activebackground="#dbeafe", activeforeground="#1e40af",
            padx=6, pady=0,
        )
        self._bind_hover(self._project_url_browse_btn, "Open the active website URL in your default web browser.")
        self.ctx_task_info_var = tk.StringVar(value="")
        self.ctx_task_info_lbl = tk.Label(
            self.ctx_info_bar, textvariable=self.ctx_task_info_var, bg=UI_HDR_BG, fg="#0c2d57",
            font=("Segoe UI", 9, "bold"), anchor="w", padx=2, pady=2,
        )
        self.ctx_ws_info_var = tk.StringVar(value="|  (No Project)  |  localhost (127.0.0.1)")
        self.ctx_ws_info_lbl = self.ctx_proj_info_lbl
        # Kept as internal StringVar for diagnostics/logging only (LLM list is rendered in the pane below, NOT duplicated in the header)
        self.ctx_active_llm_var = tk.StringVar(value="")
        self._bind_hover(
            self.ctx_proj_info_lbl,
            "Active Project Name, Project Type, and Root Folder.",
        )
        self._bind_hover(
            self.ctx_host_info_lbl,
            "Active Workspace Hostname (IP) and running Services.",
        )
        self.led_chk_btn = None
        self._bind_hover(self.ctx_hdr, "Active Workspace status (Green=Ready | Amber=Warning | Red=Offline).")
        self._bind_hover(self.ctx_status_lbl, "Overall workspace status (Green=Ready | Amber=Warning | Red=Offline).")
        self.ctx_hdr_bar = ctx_hdr_bar
        self.ctx_hdr_r = ctx_hdr_r
        self.active_skills_var = tk.StringVar(value="")
        self.active_skills_lbl = tk.Label(ctx_box, textvariable=self.active_skills_var, bg=UI_BG, fg="#1e7a46", font=("Segoe UI", 8, "bold"), anchor="w", padx=8, pady=1)
        self.ctx_body = ttk.Frame(ctx_box, padding=(4, 4, 4, 2))
        self.ctx_body.pack(fill="both", expand=True)
        ctx_body = self.ctx_body

        list_wrap = tk.Frame(ctx_body, bg="#ffffff", bd=1, relief="sunken")
        list_wrap.pack(fill="both", expand=True)
        self.ctx_canvas = tk.Canvas(list_wrap, bg="#ffffff", highlightthickness=0, height=self._px(84))
        ctx_sb = ttk.Scrollbar(list_wrap, orient="vertical", command=self.ctx_canvas.yview)
        self.ctx_list_frame = tk.Frame(self.ctx_canvas, bg="#ffffff", padx=6, pady=4)
        self._ctx_win_id = self.ctx_canvas.create_window((0, 0), window=self.ctx_list_frame, anchor="nw")

        def _on_ctx_yscroll(first: str, last: str) -> None:
            ctx_sb.set(first, last)
            self._update_ctx_more_indicator()

        self.ctx_canvas.configure(yscrollcommand=_on_ctx_yscroll)
        self.ctx_canvas.pack(side="left", fill="both", expand=True)
        ctx_sb.pack(side="right", fill="y")
        self.ctx_list_frame.bind(
            "<Configure>",
            lambda _e: (
                self.ctx_canvas.configure(scrollregion=self.ctx_canvas.bbox("all")),
                self._update_ctx_more_indicator(),
            ),
        )
        self.ctx_canvas.bind(
            "<Configure>",
            lambda e: (
                self.ctx_canvas.itemconfigure(self._ctx_win_id, width=e.width),
                self._update_ctx_more_indicator(),
            ),
        )
        # Compact bottom-right '+ Add LLM' + up/down collapse icon button inside Active Workspace
        self.ctx_foot_bar = tk.Frame(ctx_body, bg=UI_BG)
        self.ctx_foot_bar.pack(fill="x", pady=(2, 0))
        self.toggle_panels_btn = tk.Button(
            self.ctx_foot_bar, text="\u25b2", command=self._toggle_console_top_panels,
            font=("Segoe UI", 8, "bold"), relief="raised", bd=1, cursor="hand2",
            bg=BTN_EN_BG, fg=BTN_EN_FG, activebackground=BTN_EN_ACT, activeforeground=BTN_EN_FG,
            width=3, padx=2, pady=0,
        )
        self.toggle_panels_btn.pack(side="right")
        self._bind_hover(self.toggle_panels_btn, "Collapse the Active Workspace panel.")
        self._add_llm_btn = tk.Button(
            self.ctx_foot_bar, text="+ Add LLM", command=self._add_console_llm_slot,
            font=("Segoe UI", 8, "bold"), relief="raised", bd=1, cursor="hand2",
            bg=BTN_EN_BG, fg=BTN_EN_FG, activebackground=BTN_EN_ACT, activeforeground=BTN_EN_FG,
            padx=8, pady=0,
        )
        self._add_llm_btn.pack(side="right", padx=(0, 6))
        self._bind_hover(self._add_llm_btn, "Add a new LLM Server / Model (maximum 3 listed at one time).")

        self._ctx_restore_btn = tk.Button(
            ctx_hdr_r, text="\u25bc", command=self._toggle_console_top_panels,
            font=("Segoe UI", 8, "bold"), relief="raised", bd=1, cursor="hand2",
            bg=BTN_EN_BG, fg=BTN_EN_FG, activebackground=BTN_EN_ACT, activeforeground=BTN_EN_FG,
            width=3, padx=2, pady=0,
        )
        self._bind_hover(self._ctx_restore_btn, "Expand the Active Workspace panel.")

        self._led_rows: dict[str, tuple[tk.Canvas, int, tk.Label]] = {}
        self.console_paned.add(self.ctx_box, minsize=0, height=self._px(112), stretch="never")

        # Pane 2: Embedded Cline + Optional Side-by-Side Right Pane (Project/Task Folder or Project-Type-aware CLI)
        self.resp_box = ttk.Frame(self.console_paned)
        self._console_split_mode: str = "cline_only"  # cline_only | split | workspace_only
        self.split_ctrl_bar = tk.Frame(self.resp_box, bg=UI_HDR_BG, bd=1, relief="groove", padx=4, pady=3)
        self.clear_history_btn = tk.Button(
            self.split_ctrl_bar, text="Clear Cline", command=self.clear_console_history,
            font=("Segoe UI", 9, "bold"), relief="raised", bd=1, cursor="hand2",
            bg=BTN_EN_BG, fg=BTN_EN_FG, activebackground=BTN_EN_ACT, padx=8, pady=1,
        )
        self.clear_history_btn.pack(side="left", padx=(2, 10), pady=1)
        self._bind_hover(self.clear_history_btn, "Archive the current Cline conversation to History\\ and start a fresh Cline session.")
        self.new_cline_session_btn = self.clear_history_btn

        self.split_task_var = tk.StringVar(value="Task: (General Session)")
        self.split_task_lbl = tk.Label(
            self.split_ctrl_bar, textvariable=self.split_task_var, bg=UI_HDR_BG, fg="#475569",
            font=("Segoe UI", 9, "bold"), anchor="w", cursor="hand2",
        )
        self.split_task_lbl.pack(side="left", padx=(2, 10), pady=1)
        self.split_task_lbl.bind("<Button-1>", lambda _e: self._open_task_in_right_pane())
        self._bind_hover(self.split_task_lbl, "Active Task / Issue bound to the current Cline session — click to display/edit in the Right Pane.")

        # Right-side unified layout & right-pane controls (zero overlapping left/right arrows)
        self.split_close_btn = tk.Button(
            self.split_ctrl_bar, text="\u2715", command=lambda: self.set_console_split_mode("cline_only"),
            font=("Segoe UI", 9, "bold"), relief="raised", bd=1, cursor="hand2",
            bg=BTN_EN_BG, fg=BTN_EN_FG, activebackground=BTN_EN_ACT, padx=6, pady=1,
        )
        self._bind_hover(self.split_close_btn, "Close the right pane and display Cline Only.")
        self.split_expand_btn = tk.Button(
            self.split_ctrl_bar, text="\u2922 Full", command=self._on_split_toggle_expand,
            font=("Segoe UI", 9, "bold"), relief="raised", bd=1, cursor="hand2",
            bg=BTN_EN_BG, fg=BTN_EN_FG, activebackground=BTN_EN_ACT, padx=8, pady=1,
        )
        self._bind_hover(self.split_expand_btn, "Toggle right pane between Side-by-Side Split and Full Width.")
        self.split_ws_rdp_btn = tk.Button(
            self.split_ctrl_bar, text="RDP", command=self._launch_active_workspace_rdp,
            font=("Segoe UI", 9, "bold"), relief="raised", bd=1, cursor="hand2",
            bg=BTN_EN_BG, fg=BTN_EN_FG, activebackground=BTN_EN_ACT, padx=8, pady=1,
        )
        self._bind_hover(self.split_ws_rdp_btn, "Launch native Remote Desktop (mstsc.exe) for the active remote Workspace.")
        self.split_ws_mode_var = tk.StringVar(value="Cline Only")
        self.split_ws_mode_cb = ttk.Combobox(
            self.split_ctrl_bar, textvariable=self.split_ws_mode_var, state="readonly", width=22,
            font=("Segoe UI", 9),
            values=("Cline Only", "Task / Issue", "Project Folder", "PowerShell"),
        )
        self.split_ws_mode_cb.pack(side="right", padx=(4, 4), pady=1)
        self.split_ws_mode_cb.bind("<<ComboboxSelected>>", lambda _e: self._on_workspace_mode_changed())
        self._bind_hover(self.split_ws_mode_cb, "Choose 'Cline Only' or select a Right Pane view (Current Task / Issue, Folder, CLI, or Open Interpreter).")
        self.split_pane_lbl = tk.Label(
            self.split_ctrl_bar, text="Right Pane:", bg=UI_HDR_BG, fg="#1f2937",
            font=("Segoe UI", 9, "bold"), anchor="e",
        )
        self.split_pane_lbl.pack(side="right", padx=(6, 2), pady=1)
        self.split_ws_var = tk.StringVar(value="Workspace: localhost")
        self.split_ws_lbl = tk.Label(
            self.split_ctrl_bar, textvariable=self.split_ws_var, bg=UI_HDR_BG, fg="#374151",
            font=("Segoe UI", 9), anchor="e",
        )
        self.split_ws_lbl.pack(side="right", padx=(8, 4), pady=1)

        self.console_split = tk.PanedWindow(
            self.resp_box, orient="horizontal", sashwidth=6, sashrelief="raised", bg="#cccccc",
        )
        self._cline_min_autoscale_w = self._px(420)
        self._ws_min_autoscale_w = self._px(380)
        self.cline_embed = ecl.EmbeddedClineHost(
            self.console_split,
            command_builder=self._build_embedded_cline_cmd,
            on_status=lambda m: self.activity_var.set(m) if hasattr(self, "activity_var") else None,
            on_console_error=self._on_embedded_cline_console_error,
            hover_binder=self._bind_hover,
            logs_dir_provider=self._get_cline_logs_dir,
            root_logs_dir_provider=lambda: IDE_ROOT / "Logs",
            context_provider=self._get_cline_capture_context,
            headless=self._start_hidden,
            min_autoscale_width=self._cline_min_autoscale_w,
            enter_inserts_newline=True,
        )
        self.workspace_embed = ecl.EmbeddedClineHost(
            self.console_split,
            command_builder=self._build_embedded_workspace_cmd,
            on_status=lambda m: self.activity_var.set(m) if hasattr(self, "activity_var") else None,
            hover_binder=self._bind_hover,
            headless=self._start_hidden,
            min_autoscale_width=self._ws_min_autoscale_w,
            placeholder_text="Target Workspace terminal will attach here.",
            enable_capture=False,
        )
        self.folder_pane = ecl.EmbeddedFolderPane(
            self.console_split,
            on_status=lambda m: self.activity_var.set(m) if hasattr(self, "activity_var") else None,
            hover_binder=self._bind_hover,
        )
        self.task_pane = ecl.EmbeddedTaskPane(
            self.console_split,
            on_select_task=self._on_right_pane_select_task,
            on_save_task=self._on_right_pane_save_task,
            on_refresh=self._sync_task_pane_target,
            on_open_explorer=self._open_task_in_project_explorer,
            on_status=lambda m: self.activity_var.set(m) if hasattr(self, "activity_var") else None,
            hover_binder=self._bind_hover,
        )
        self.console_split.add(self.cline_embed, minsize=0, stretch="always")
        self.console_split.bind("<Configure>", lambda _e: self._sync_split_overlays())
        self.console_split.bind("<B1-Motion>", lambda _e: self._sync_split_overlays())
        self.console_split.bind("<ButtonRelease-1>", lambda _e: self._sync_split_overlays())

        # Slim dark-surface bottom action bar directly below Embedded Cline matching Chat UI's rounded Send ➤ aesthetic
        self._cline_footer_default_hint = "Enter / Send \u27a4: submit  \u00b7  Shift+Enter: new line"
        self.cline_footer_bar = chat_ui.ctk.CTkFrame(
            self.resp_box, fg_color=chat_ui.BG_SURFACE, corner_radius=0,
            border_width=1, border_color=chat_ui.BORDER_SUBTLE,
        )
        self.cline_footer_hint_lbl = chat_ui.ctk.CTkLabel(
            self.cline_footer_bar,
            text=self._cline_footer_default_hint,
            text_color=chat_ui.FG_HINT, font=("Segoe UI", max(14, self._px(14))), anchor="w",
        )
        self.cline_footer_hint_lbl.pack(side="left", padx=(14, 10), pady=6)
        self.cline_send_btn = chat_ui.ctk.CTkButton(
            self.cline_footer_bar, text="Send \u27a4", width=self._px(110), height=self._px(38), corner_radius=8,
            fg_color=chat_ui.BG_BTN_PRI, hover_color=chat_ui.BG_BTN_PRI_H, text_color=chat_ui.FG_WHITE,
            font=("Segoe UI", max(15, self._px(16)), "bold"), command=self._send_embedded_cline_input,
        )
        self.cline_send_btn.pack(side="right", padx=(6, 12), pady=6)
        self._bind_hover(
            self.cline_send_btn,
            "Submit your typed prompt in Cline (Enter or Send submits; Shift+Enter adds a new line).",
        )

        # Native pure-Python CustomTkinter Chat UI panel (toggles instantaneously with Embedded Cline UI; zero Edge)
        self._simple_chat_active: bool = False
        self._simple_chat_slot: int | None = None
        self.chat_ui_panel = chat_ui.NativeChatUIFrame(
            self.resp_box,
            on_return_to_cline=lambda: self.toggle_simple_chat_ui(None),
            show_thinking_provider=lambda: bool(self.show_thinking_var.get()) if hasattr(self, "show_thinking_var") else True,
            on_status=lambda m: self.activity_var.set(m) if hasattr(self, "activity_var") else None,
            vault_path=self._vault_path,
        )

        self.chat_out = scrolledtext.ScrolledText(
            self.resp_box, state="disabled", wrap="word", font=("Segoe UI", 10), bg=UI_CARD_BG, fg="#000000",
            borderwidth=0, highlightthickness=0, padx=10, pady=8,
        )
        self.chat_out.tag_config("user", foreground="#000000", font=("Segoe UI", 10, "bold"))
        self.chat_out.tag_config("cline", foreground="#000000", font=("Segoe UI", 10, "bold"))
        self.chat_out.tag_config("think", foreground="#475569", font=("Segoe UI", 9, "italic"))
        self.chat_out.tag_config("err", foreground=BRAG_STATUS_FG["red"], font=("Segoe UI", 10, "bold"))
        self.chat_out.tag_config("diag", foreground="#000000", font=("Segoe UI", 10, "bold"))
        self.chat_out.tag_config("tui_box", foreground="#58a6ff", font=("Consolas", 9, "bold"))
        self.chat_out.tag_config("tui_meta", foreground="#8b949e", font=("Consolas", 9))
        self.chat_out.tag_config("tui_user_hdr", foreground="#58a6ff", font=("Consolas", 10, "bold"), spacing1=8)
        self.chat_out.tag_config("tui_user_body", foreground="#ffffff", background="#161b22", font=("Consolas", 10), lmargin1=14, lmargin2=14, rmargin=10, spacing1=3, spacing3=5)
        self.chat_out.tag_config("tui_ai_hdr", foreground="#3fb950", font=("Consolas", 10, "bold"), spacing1=8)
        self.chat_out.tag_config("tui_ai_body", foreground="#e6edf3", font=("Consolas", 10), lmargin1=14, lmargin2=14, rmargin=10)
        self.chat_out.tag_config("tui_think", foreground="#8b949e", font=("Consolas", 9, "italic"), lmargin1=14, lmargin2=14, rmargin=10)
        self.chat_out.tag_config("tui_done", foreground="#6e7681", font=("Consolas", 8), lmargin1=14, spacing1=4, spacing3=6)
        self.chat_out.tag_config("tui_err", foreground="#f85149", font=("Consolas", 10, "bold"), lmargin1=14)
        self.console_paned.add(self.resp_box, minsize=self._px(120), stretch="always")

        # Pane 3: Fixed-Height Live Activity Pane (shown only in non-embedded modes e.g. Direct Chat / Chat UI)
        self.act_bar = tk.Frame(self.console_paned, bg=UI_BAR_BG, bd=1, relief="sunken", padx=6, pady=3)
        self.activity_var = tk.StringVar(value="Idle - Ready")
        w_stop, self.stop_btn = self._make_sq_btn(
            self.act_bar, "Clear", self._on_cancel_or_clear,
            "Disabled: no AI request is running and both Response and Send panels are empty.",
            size=38, state="disabled",
        )
        self._stop_btn_wrap = w_stop
        self.cancel_clear_btn = self.stop_btn
        w_stop.pack(side="right", anchor="center")
        self._act_title_lbl = tk.Label(self.act_bar, text="Activity:", bg=UI_BAR_BG, fg="#000000", font=("Segoe UI", 9, "bold"))
        self._act_title_lbl.pack(side="left")
        self._act_msg_lbl = tk.Label(self.act_bar, textvariable=self.activity_var, bg=UI_BAR_BG, fg="#000000",
                                     font=("Consolas", 9), anchor="w")
        self._act_msg_lbl.pack(side="left", fill="both", expand=True, padx=6)

        # Pane 4: User Input Pane (shown only in non-embedded modes e.g. Direct Chat / Chat UI)
        self.inp_box = tk.Frame(self.console_paned, bg=UI_BG, padx=2, pady=2)
        w_send, self.send_btn = self._make_sq_btn(
            self.inp_box, "Send", self._send_chat,
            "Send your instruction to the active AI agent (Enter; Shift+Enter for newline; enabled only when ready and input is non-empty).",
            size=72, state="disabled",
        )
        self._send_btn_wrap = w_send
        w_send.pack(side="right", anchor="center")
        self._chat_in_frame = tk.Frame(self.inp_box, bg=UI_BG, bd=0, highlightthickness=0)
        self._chat_in_frame.pack(side="left", fill="both", expand=True, padx=(0, 6))
        self._chat_prompt_lbl = tk.Label(
            self._chat_in_frame, text="\u276f", bg="#0d1117", fg="#58a6ff",
            font=("Consolas", 11, "bold"), anchor="n", padx=8, pady=6,
        )
        self.chat_in = tk.Text(self._chat_in_frame, height=4, wrap="word", font=("Segoe UI", 10), bg="#ffffff", fg="#000000", insertbackground="#000000")
        self.chat_in.pack(side="left", fill="both", expand=True)
        self.chat_in.bind("<Return>", self._on_chat_in_return)
        self.chat_in.bind("<KP_Enter>", self._on_chat_in_return)
        self.chat_in.bind("<Shift-Return>", lambda _e: None)
        self.chat_in.bind("<Shift-KP_Enter>", lambda _e: None)
        self.chat_in.bind("<KeyRelease>", self._on_input_change)
        self.chat_in.bind("<<Paste>>", lambda _e: self.after(10, self._on_input_change))
        self.chat_in.bind("<<Cut>>", lambda _e: self.after(10, self._on_input_change))
        self._sync_console_view_mode(launch_cline=False)

        # Keep Activity bar fixed height when dragging splitters above or below it
        self.console_paned.bind("<ButtonPress-1>", self._on_console_sash_press)
        self.console_paned.bind("<B1-Motion>", self._on_console_sash_drag)
        self.console_paned.bind("<ButtonRelease-1>", self._on_console_sash_release)

    def _on_chat_in_return(self, event: tk.Event | None = None) -> str | None:
        """Enter sends the instruction; Shift+Enter inserts a newline."""
        if event is not None and bool(getattr(event, "state", 0) & 0x0001):
            return None
        self._send_chat()
        return "break"

    def _on_ctx_more_click(self, _event=None) -> None:
        if hasattr(self, "ctx_canvas"):
            self.ctx_canvas.yview_scroll(2, "units")
            self._update_ctx_more_indicator()

    def _update_ctx_more_indicator(self) -> None:
        """Show 'More ▼' at bottom-right of Active Workspace whenever items are hidden below the viewport."""
        if not hasattr(self, "ctx_more_lbl") or not hasattr(self, "ctx_canvas"):
            return
        try:
            req_h = self.ctx_list_frame.winfo_reqheight()
            vis_h = self.ctx_canvas.winfo_height()
            if vis_h <= 1:
                vis_h = self.ctx_canvas.winfo_reqheight()
            _top, bot = self.ctx_canvas.yview()
            has_hidden = (req_h > vis_h + 2) and (bot < 0.995)
            if has_hidden == self._ctx_more_shown:
                return
            self._ctx_more_shown = has_hidden
            if has_hidden:
                self.ctx_more_lbl.configure(text="More \u25bc", bg=UI_HDR_BG, fg="#000000", cursor="hand2")
            else:
                self.ctx_more_lbl.configure(text="", bg=UI_HDR_BG, cursor="arrow")
        except tk.TclError:
            pass

    def _autosize_ctx_box(self, max_items: int = 8) -> int:
        """Automatically size Active Project list panel height to match the number of displayed LLM rows (1..3)."""
        if not hasattr(self, "ctx_box") or not hasattr(self, "ctx_list_frame"):
            return 0
        self.ctx_list_frame.update_idletasks()
        hdr_w = getattr(self, "ctx_hdr_bar", self.ctx_hdr)
        hdr_w.update_idletasks()
        rows = self.ctx_list_frame.winfo_children()
        eff_max = self.MAX_LISTED_LLMS
        vis_n = min(len(rows), max(1, eff_max))
        if rows:
            row_h_sum = sum(max(r.winfo_reqheight(), self._px(24)) + 2 for r in rows[:vis_n])
        else:
            row_h_sum = self._px(26)
        canvas_h = row_h_sum + self._px(10)
        if hasattr(self, "ctx_canvas"):
            try:
                self.ctx_canvas.configure(height=canvas_h)
            except tk.TclError:
                pass
        hdr_h = max(hdr_w.winfo_reqheight(), self._px(24))
        sk_h = (
            self.active_skills_lbl.winfo_reqheight()
            if (hasattr(self, "active_skills_lbl") and self.active_skills_lbl.winfo_manager())
            else 0
        )
        foot_h = (
            max(self.ctx_foot_bar.winfo_reqheight(), self._px(20)) + 2
            if (hasattr(self, "ctx_foot_bar") and self.ctx_foot_bar.winfo_manager())
            else 0
        )
        target_h = hdr_h + sk_h + canvas_h + foot_h + self._px(12)
        self._saved_top_heights = (self._top_panel_max_h(), target_h)
        if not self._top_panels_hidden and not self._workspace_hidden and str(self.ctx_box) in self._pane_names():
            self.console_paned.paneconfigure(self.ctx_box, height=target_h)
        self.after_idle(self._update_ctx_more_indicator)
        if not self._start_hidden and hasattr(self, "_sync_split_overlays"):
            self.after_idle(self._sync_split_overlays)
        return target_h

    def _pane_names(self) -> list[str]:
        return [str(p) for p in self.console_paned.panes()]

    def _top_panel_max_h(self) -> int:
        """Exact natural height required to fit all visible controls in the Console top panel."""
        self.console_top_panel.update_idletasks()
        return max(40, self.console_top_panel.winfo_reqheight() + 2)

    def move_top_panel_splitter(self, target_y: int) -> None:
        """Clamp the Project controls panel sash between 0 (hidden) and its exact control height."""
        panes = self._pane_names()
        key = str(self.console_top_panel)
        if not panes or key not in panes:
            return
        idx = panes.index(key)
        sash_w = int(self.console_paned.cget("sashwidth") or 6)
        base_y = (self.console_paned.sash_coord(idx - 1)[1] + sash_w) if idx > 0 else 0
        clamped = max(0, min(int(target_y), self._top_panel_max_h()))
        self.console_paned.paneconfigure(self.console_top_panel, height="")
        self.console_paned.sash_place(idx, 0, base_y + clamped)

    def _select_preferred_hub_llm_slot(self) -> dict | None:
        """Select the Hub's active LLM slot strictly from SQLite llm_slots (respecting Console selection & LLM 1 -> 2 -> 3 ladder)."""
        selected_nums = set(self.get_selected_llm_slots()) if hasattr(self, "get_selected_llm_slots") else set()
        slots = sorted(self._llm_slots or [], key=lambda x: int(x.get("slot", 9)))
        pool = [s for s in slots if (not selected_nums or int(s.get("slot", 0)) in selected_nums) and s.get("enabled")]
        if not pool:
            pool = [s for s in slots if s.get("enabled")] or slots
        # Prefer first ONLINE & REACHABLE slot (server online AND model available) in strict LLM 1 -> LLM 2 -> LLM 3 order
        for s in pool:
            sn = int(s.get("slot", 0))
            if self._llm_slot_health_mode(sn) == "online" and (s.get("model") or "").strip():
                return s
        # Fallback: first configured slot in pool (LLM 1 first) only before probes complete
        for s in pool:
            if s.get("model") or s.get("base_url") or s.get("provider") == "gemini":
                return s
        return pool[0] if pool else None

    def _expand_local_llm_context_for_router(self, slot: dict, required_tokens: int) -> tuple[bool, int, str]:
        """Auto-Router Option A callback: expand managed LocalLLM context window, sync SQLite & UI cleanly."""
        root = Path((self.port_dir_v.get().strip() if hasattr(self, "port_dir_v") else "") or str(IDE_ROOT))
        ok, new_ctx, msg = pllm.expand_portable_llm_context(
            root, slot, int(required_tokens or 0),
            on_status=lambda m: self._q.put(("act", m)),
        )
        if ok and new_ctx > 0:
            self._started_portable_llm = True
            snum = int(slot.get("slot") or 0)
            bk.set_live_slot_context(snum, new_ctx)
            try:
                saved = bk.save_llm_slot(
                    snum,
                    str(slot.get("name") or f"LLM {snum}"),
                    str(slot.get("tier") or "Local"),
                    str(slot.get("provider") or "openai"),
                    str(slot.get("base_url") or ""),
                    str(slot.get("model") or ""),
                    int(new_ctx),
                    int(slot.get("max_tokens") or 16384),
                    bool(slot.get("enabled", 1)),
                    db_path=self._db_path,
                )
                self._llm_slots = [saved if int(x["slot"]) == snum else x for x in self._llm_slots]
            except Exception:
                pass
            self._q.put(("act", msg))
        return ok, new_ctx, msg

    def _open_threadsafe_modal_dialog(
        self,
        title: str,
        build_body_fn,
        *,
        default_value,
        ev: threading.Event,
        out_box: list,
        timeout_sec: float = 120.0,
    ) -> int:
        """Open a non-nested-loop modal Toplevel on the Tk main thread with guaranteed grab_release & auto-timeout cleanup."""
        modals = getattr(self, "_active_modal_dialogs", None)
        if not isinstance(modals, dict):
            modals = {}
            self._active_modal_dialogs = modals
        token = int(getattr(self, "_modal_seq", 0)) + 1
        self._modal_seq = token
        if getattr(self, "_closing", False):
            out_box[0] = default_value
            ev.set()
            return token
        closed = [False]
        timer_id: list[str | None] = [None]
        dlg = tk.Toplevel(self)
        dlg.withdraw()
        dlg.title(title)
        try:
            dlg.transient(self)
        except Exception:
            pass
        dlg.resizable(False, False)

        def _finish(val=default_value) -> None:
            if closed[0]:
                return
            closed[0] = True
            out_box[0] = val
            tid = timer_id[0]
            timer_id[0] = None
            if tid is not None:
                try:
                    dlg.after_cancel(tid)
                except Exception:
                    pass
            modals.pop(token, None)
            try:
                dlg.grab_release()
            except Exception:
                pass
            try:
                if dlg.winfo_exists():
                    dlg.destroy()
            except Exception:
                pass
            ev.set()

        modals[token] = lambda: _finish(default_value)
        try:
            build_body_fn(dlg, _finish)
            dlg.protocol("WM_DELETE_WINDOW", lambda: _finish(default_value))
            dlg.bind("<Escape>", lambda _e: _finish(default_value))
            chat_ui.center_window_over_parent(dlg, self)
            dlg.deiconify()
            try:
                dlg.lift()
                dlg.attributes("-topmost", True)
                dlg.after(250, lambda: (dlg.winfo_exists() and dlg.attributes("-topmost", False)))
            except Exception:
                pass
            try:
                dlg.focus_force()
            except Exception:
                pass
            try:
                dlg.grab_set()
            except Exception:
                pass
            t_ms = max(100, int(round(float(timeout_sec or 120.0) * 1000.0)))
            timer_id[0] = dlg.after(t_ms, lambda: _finish(default_value))
        except Exception:
            _finish(default_value)
        return token

    def _show_auto_router_switch_dialog(self, req: dict, ev: threading.Event, choice: list, timeout_sec: float = 120.0) -> int:
        """Render the Auto-Router LLM switch dialog strictly on the Tk main thread (zero cross-thread Tk / wait_window freeze)."""
        from_lbl = f"LLM {req.get('from_slot', '')}: {req.get('from_name', '')} ({req.get('from_model', '')})"
        to_lbl = f"LLM {req.get('to_slot', '')}: {req.get('to_name', '')} ({req.get('to_model', '')})"
        why = str(req.get("reason") or "Auto Select recommends switching LLM server/model.").strip()
        is_mand = bool(req.get("is_mandatory"))
        can_compact = bool(req.get("can_compact"))
        from_short = str(req.get("from_name") or f"LLM {req.get('from_slot', '')}")[:22]
        to_short = str(req.get("to_name") or f"LLM {req.get('to_slot', '')}")[:22]
        default_val = "cancel" if is_mand else "stay"

        def _build(dlg: tk.Toplevel, _pick) -> None:
            frm = ttk.Frame(dlg, padding=14)
            frm.pack(fill="both", expand=True)
            hdr = (
                f"{from_short} cannot complete this request as-is — choose how to proceed:"
                if is_mand
                else "Auto Select recommends switching LLM Server / Model:"
            )
            ttk.Label(frm, text=hdr, font=("Segoe UI", 9, "bold"), wraplength=460, justify="left").pack(anchor="w", pady=(0, 8))
            ttk.Label(
                frm,
                text=f"Current:  {from_lbl}\nProposed: {to_lbl}\n\nWhy: {why}",
                font=("Segoe UI", 9), wraplength=460, justify="left",
            ).pack(anchor="w", pady=(0, 10))
            note = (
                f"Auto-cancels in {int(timeout_sec)}s if no option is selected."
                if is_mand
                else f"If you stay on the current LLM, this choice is remembered for this session (auto-stays in {int(timeout_sec)}s)."
            )
            ttk.Label(frm, text=note, font=("Segoe UI", 8), foreground="#475569", wraplength=460, justify="left").pack(anchor="w", pady=(0, 10))
            btns = ttk.Frame(frm)
            btns.pack(fill="x")
            ttk.Button(btns, text=f"Switch to {to_short}", command=lambda: _pick("switch")).pack(side="left", padx=(0, 6))
            if not is_mand:
                ttk.Button(btns, text=f"Stay on {from_short} (Don't Ask Again)", command=lambda: _pick("stay")).pack(side="left", padx=(0, 6))
            else:
                if can_compact:
                    ttk.Button(btns, text="Archive & Compact", command=lambda: _pick("compact")).pack(side="left", padx=(0, 6))
                ttk.Button(btns, text="Clear Cline", command=lambda: _pick("new_session")).pack(side="left", padx=(0, 6))
                ttk.Button(btns, text="Cancel Request", command=lambda: _pick("cancel")).pack(side="right")

        return self._open_threadsafe_modal_dialog(
            "LLM Action Required — Auto Select" if is_mand else "Confirm LLM Switch — Auto Select",
            _build,
            default_value=default_val,
            ev=ev,
            out_box=choice,
            timeout_sec=timeout_sec,
        )

    def _confirm_auto_router_switch(self, req: dict, *, timeout_sec: float = 120.0) -> str | bool:
        """Ask user cleanly via the thread-safe UI queue before AutoSelect switches LLM Server / Model (never freezes or nags twice)."""
        if getattr(self, "_closing", False):
            return "cancel"
        if self._start_hidden:
            return "switch"
        why = str(req.get("reason") or "Auto Select recommends switching LLM server/model.").strip()
        is_mand = bool(req.get("is_mandatory"))
        default_val = "cancel" if is_mand else "stay"
        ev = threading.Event()
        choice = [default_val]
        tok_box: list[int] = [0]
        try:
            self._q.put(("confirm_llm_switch", (req, ev, choice, float(timeout_sec), tok_box)))
            if not ev.wait(timeout=float(timeout_sec) + 5.0):
                self._q.put(("dismiss_modal", tok_box))
        except Exception:
            return default_val
        decision = str(choice[0] or default_val)
        if decision == "new_session":
            try:
                self._q.put(("new_cline_session", None))
            except Exception:
                pass
        try:
            self._q.put(("audit_event", (
                "llm",
                "llm_switch_prompt",
                "ok" if decision == "switch" else "warn",
                {
                    "from_slot": req.get("from_slot"), "from_model": req.get("from_model"),
                    "to_slot": req.get("to_slot"), "to_model": req.get("to_model"),
                    "from_ctx": req.get("from_ctx"), "to_ctx": req.get("to_ctx"),
                    "ctx_len": int(req.get("est_tokens") or 0),
                    "is_mandatory": is_mand, "reason": why[:240], "decision": decision,
                    "approved": (decision == "switch"),
                },
            )))
        except Exception:
            pass
        return decision

    def _show_thinking_loop_dialog(self, info: dict, ev: threading.Event, ans: list, timeout_sec: float = 120.0) -> int:
        """Render the thinking-loop intervention prompt strictly on the Tk main thread with auto-timeout cleanup."""
        slot_lbl = f"LLM {info.get('slot', '')} ({info.get('model', '')})"
        why = str(info.get("reason") or "Repetitive thinking loop detected").strip()
        exc = str(info.get("excerpt") or "").strip()
        exc_blk = f"\nRepeating excerpt:\n\"{exc}\"\n" if exc else ""
        msg = (
            f"{slot_lbl} appears to be looping or stuck in its thinking:\n\n"
            f"Reason: {why}\n"
            f"{exc_blk}\n"
            "Do you want to stop generation now so you can redirect or clarify?\n\n"
            "• Click Stop Generation to interrupt now.\n"
            f"• Click Keep Thinking to let the LLM continue (auto-continues in {int(timeout_sec)}s)."
        )

        def _build(dlg: tk.Toplevel, _pick) -> None:
            frm = ttk.Frame(dlg, padding=14)
            frm.pack(fill="both", expand=True)
            ttk.Label(frm, text=msg, font=("Segoe UI", 9), wraplength=460, justify="left").pack(anchor="w", pady=(0, 12))
            btns = ttk.Frame(frm)
            btns.pack(fill="x")
            ttk.Button(btns, text="Stop Generation", command=lambda: _pick(True)).pack(side="left", padx=(0, 6))
            ttk.Button(btns, text="Keep Thinking", command=lambda: _pick(False)).pack(side="right")

        return self._open_threadsafe_modal_dialog(
            "LLM Thinking Loop Detected",
            _build,
            default_value=False,
            ev=ev,
            out_box=ans,
            timeout_sec=timeout_sec,
        )

    def _confirm_thinking_loop_stop(self, info: dict, *, timeout_sec: float = 120.0) -> bool:
        """Ask user intervention via the thread-safe UI queue when the LLM's thinking loops or stalls."""
        if getattr(self, "_closing", False):
            return True
        if self._start_hidden:
            return True
        ev = threading.Event()
        ans = [False]
        tok_box: list[int] = [0]
        try:
            self._q.put(("confirm_loop_stop", (info, ev, ans, float(timeout_sec), tok_box)))
            if not ev.wait(timeout=float(timeout_sec) + 5.0):
                self._q.put(("dismiss_modal", tok_box))
        except Exception:
            return False
        return bool(ans[0])

    def _schedule_local_kv_prewarm(self, *, delay_ms: int = 1500, work_dir: str = "", conv_id: str | None = None) -> None:
        """Debounced speculative KV-cache pre-warm for LocalLLM on startup / Project open / Task switch."""
        if self._start_hidden or getattr(self, "_closing", False):
            return
        old_job = getattr(self, "_kv_prewarm_job", None)
        if old_job is not None:
            try:
                self.after_cancel(old_job)
            except Exception:
                pass
            self._kv_prewarm_job = None

        def _fire() -> None:
            self._kv_prewarm_job = None
            if self._start_hidden or getattr(self, "_closing", False):
                return
            rtr = getattr(self, "_auto_router", None)
            if rtr is None or not getattr(rtr, "is_running", False):
                return
            loc = next(
                (
                    s for s in (self._llm_slots or [])
                    if s.get("enabled", 1)
                    and (s.get("tier") or "Local") == "Local"
                    and bk.is_localhost_url(str(s.get("base_url") or ""))
                    and self._llm_slot_health_mode(int(s.get("slot") or 0)) == "online"
                ),
                None,
            )
            if loc is None:
                return
            wdir = (work_dir or (self.topic_dir_var.get().strip() if hasattr(self, "topic_dir_var") else "") or str(IDE_ROOT)).strip()
            sid = conv_id if conv_id is not None else self._conv_id
            sess = bk.get_cline_session(session_id=(sid or None), cwd=wdir)
            mpath = str((sess or {}).get("messages_path") or "").strip() or None
            mode_now = (getattr(self, "_cline_mode", "Plan") or "Plan").strip().lower()
            rtr.prewarm_local_context(loc, mpath, self._active_context_archive_dir(), mode=mode_now)

        try:
            self._kv_prewarm_job = self.after(max(200, int(delay_ms)), _fire)
        except tk.TclError:
            pass

    def _preflight_trim_cline_session(
        self, work_dir: str, conv_id: str | None = None, *, task_dir: str = "",
    ) -> dict:
        """Before launching/resuming Embedded Cline, archive & trim any oversized .messages.json on disk."""
        if self._start_hidden:
            return {"trimmed": False}
        try:
            sess = bk.get_cline_session(session_id=(conv_id or None), cwd=work_dir)
            mpath = str((sess or {}).get("messages_path") or "").strip()
            if not mpath:
                return {"trimmed": False}
            # Size against the active Local LLM context window (falling back to 32,768)
            loc_slots = [
                s for s in (self._llm_slots or [])
                if s.get("enabled", 1) and (s.get("tier") or "Local") == "Local"
            ]
            if loc_slots:
                eff_ctx = max(16384, int(bk._effective_slot_context(loc_slots[0]) or 32768))
            else:
                eff_ctx = 32768
            tdir = (task_dir or getattr(self, "_task_dir", "") or "").strip()
            arch_dir = (Path(tdir) / "History") if (tdir and Path(tdir).is_dir()) else (
                (Path(work_dir) / "History") if (work_dir and Path(work_dir).is_dir()) else (IDE_ROOT / "History")
            )
            res = bk.archive_and_trim_cline_session_file(mpath, eff_ctx, archive_dir=arch_dir)
            if res.get("trimmed"):
                aname = Path(res["archive_path"]).name if res.get("archive_path") else "History"
                msg = (
                    f"Prepared session for fast startup: archived ~{res['before_tokens']:,} → "
                    f"~{res['after_tokens']:,} tok ({res['archived_messages']} older msgs → {aname})."
                )
                if hasattr(self, "activity_var"):
                    self.activity_var.set(msg)
                self._audit_event("llm", "prelaunch_session_archive", "ok", {
                    "session_id": res.get("session_id"),
                    "before_ctx_len": res.get("before_tokens"),
                    "after_ctx_len": res.get("after_tokens"),
                    "archived_messages": res.get("archived_messages"),
                    "archive_file": aname,
                })
            return res
        except Exception:
            return {"trimmed": False}

    def _active_context_archive_dir(self) -> Path:
        """Return <Active Task>\\History (or <Active Project>\\History) for secret-redacted auto-compacted context archives."""
        tdir = (getattr(self, "_task_dir", "") or "").strip()
        if tdir and Path(tdir).is_dir():
            return Path(tdir) / "History"
        pdir = (self.topic_dir_var.get().strip() if hasattr(self, "topic_dir_var") else "")
        if pdir and Path(pdir).is_dir():
            return Path(pdir) / "History"
        return IDE_ROOT / "History"

    def _ensure_auto_router(self):
        """Start/refresh the in-process loopback OpenAI-compatible Auto-Router proxy for per-turn Cline routing & thinking filter."""
        try:
            self._auto_router = bk.start_auto_router(
                slots_provider=lambda: list(self._llm_slots or []),
                states_provider=lambda: dict(self._llm_slot_states or {}),
                vault_path=self._vault_path,
                on_route=lambda info: self._q.put(("auto_route_hit", info)),
                show_thinking_provider=lambda: bool(self.show_thinking_var.get()) if hasattr(self, "show_thinking_var") else True,
                selected_slots_provider=lambda: (None if self._llm_auto_var.get() else self.get_selected_llm_slots()),
                on_thinking_progress=lambda info: self._q.put(("thinking_progress", info)),
                on_exchange=lambda rec: self._q.put(("auto_route_exchange", rec)),
                local_ctx_expander=self._expand_local_llm_context_for_router,
                on_status=lambda msg: self._q.put(("act", msg)),
                on_confirm_switch=self._confirm_auto_router_switch,
                is_auto_select_provider=lambda: bool(self._llm_auto_var.get()),
                on_confirm_loop_stop=self._confirm_thinking_loop_stop,
                on_chat_ui_exit=lambda: self._q.put(("chat_ui_exit", None)),
                archive_dir_provider=self._active_context_archive_dir,
            )
        except Exception:
            self._auto_router = None
        return getattr(self, "_auto_router", None)

    def _use_auto_router_for_cline(self) -> bool:
        """Route Embedded Cline through the local loopback proxy whenever active (supports Auto-Select, single-slot & Show Thinking filter)."""
        rtr = getattr(self, "_auto_router", None)
        if rtr is None or not getattr(rtr, "is_running", False):
            return False
        enabled = [s for s in (self._llm_slots or []) if s.get("enabled", 1) and (s.get("model") or "").strip()]
        return len(enabled) >= 1

    def _toggle_show_thinking(self) -> None:
        show = bool(self.show_thinking_var.get())
        bk.set_show_thinking_enabled(show, db_path=self._db_path)
        self.save_cline_session_prefs()
        msg = (
            "Show Thinking: ON — Cline will display detailed model thinking blocks."
            if show else
            "Show Thinking: OFF — Detailed thinking hidden; pulsing Thinking... progress indicator stays active."
        )
        if hasattr(self, "help_var"):
            self.help_var.set(msg)
        if hasattr(self, "activity_var"):
            self.activity_var.set(msg)

    def _sync_cline_mode_labels(self) -> None:
        """Highlight the active side (Plan=Green or Act=Amber) on the Plan/Act slider without redundant redraws."""
        is_act = bool(self.cline_mode_act_var.get()) if hasattr(self, "cline_mode_act_var") else True
        if hasattr(self, "cline_mode_plan_lbl"):
            want_p = ("#1e7a46", "bold") if not is_act else ("#6c757d", "normal")
            if getattr(self.cline_mode_plan_lbl, "_last_lbl_st", None) != want_p:
                self.cline_mode_plan_lbl._last_lbl_st = want_p  # type: ignore[attr-defined]
                self.cline_mode_plan_lbl.configure(fg=want_p[0], font=("Segoe UI", 9, want_p[1]))
        if hasattr(self, "cline_mode_act_lbl"):
            want_a = (BRAG_STATUS_FG["amber"], "bold") if is_act else ("#6c757d", "normal")
            if getattr(self.cline_mode_act_lbl, "_last_lbl_st", None) != want_a:
                self.cline_mode_act_lbl._last_lbl_st = want_a  # type: ignore[attr-defined]
                self.cline_mode_act_lbl.configure(fg=want_a[0], font=("Segoe UI", 9, want_a[1]))
        self._sync_verify_plan_btn()

    _SESSION_PREFS_KV_KEY: str = "cline_session_ui_state"

    def _load_cline_session_prefs_dict(self, *, db_path: Path | None = None) -> dict[str, Any]:
        """Read persisted Cline session UI preferences from SQLite settings."""
        eff_db = db_path if db_path is not None else self._db_path
        try:
            raw = bk.get_app_kv(self._SESSION_PREFS_KV_KEY, "", db_path=eff_db)
            if raw:
                doc = json.loads(raw)
                if isinstance(doc, dict):
                    return doc
        except Exception:
            pass
        return {}

    def save_cline_session_prefs(self, *, db_path: Path | None = None) -> dict[str, Any]:
        """Persist all user settings relevant to the active Cline session across application restarts."""
        if getattr(self, "_building_ui", False) or getattr(self, "_restoring_session_prefs", False):
            return {}
        eff_db = db_path if db_path is not None else self._db_path
        prev = self._load_cline_session_prefs_dict(db_path=eff_db)
        by_proj = dict(prev.get("active_task_by_project") or {}) if isinstance(prev.get("active_task_by_project"), dict) else {}
        pdir = self.topic_dir_var.get().strip() if hasattr(self, "topic_dir_var") else ""
        pkey = self._norm_path(pdir)
        act_t = getattr(self, "_active_task_record", None)
        if pkey:
            if isinstance(act_t, dict) and (act_t.get("id") is not None or act_t.get("task_dir") or act_t.get("title")):
                by_proj[pkey] = {
                    "id": act_t.get("id"),
                    "task_dir": str(act_t.get("task_dir") or "").strip(),
                    "title": str(act_t.get("title") or "").strip(),
                    "item_type": str(act_t.get("item_type") or "Task").strip(),
                }
            else:
                by_proj.pop(pkey, None)
        v_hashes = dict(prev.get("verified_plan_hashes") or {}) if isinstance(prev.get("verified_plan_hashes"), dict) else {}
        v_hashes.update(getattr(self, "_verified_plan_hashes", {}) or {})
        if len(v_hashes) > 40:
            v_hashes = dict(list(v_hashes.items())[-40:])
        manual_slots = [
            int(s)
            for s, v in sorted((getattr(self, "_llm_sel_vars", None) or {}).items())
            if bool(v.get())
        ]
        state: dict[str, Any] = {
            "llm_auto": bool(self._llm_auto_var.get()) if hasattr(self, "_llm_auto_var") else True,
            "llm_selected_slots": manual_slots,
            "active_task_by_project": by_proj,
            "cline_mode": (
                "Act" if (hasattr(self, "mode_var") and self.mode_var.get().strip().lower() == "act") else "Plan"
            ),
            "web_search": bool(self.web_var.get()) if hasattr(self, "web_var") else True,
            "show_thinking": bool(self.show_thinking_var.get()) if hasattr(self, "show_thinking_var") else True,
            "right_pane_layout": str(getattr(self, "_console_split_mode", "cline_only") or "cline_only"),
            "right_pane_mode": (
                self.split_ws_mode_var.get().strip() if hasattr(self, "split_ws_mode_var") else "Cline Only"
            ),
            "top_panel_collapsed": bool(getattr(self, "_top_panels_hidden", False)),
            "verified_plan_hashes": v_hashes,
        }
        with contextlib.suppress(Exception):
            bk.set_app_kv(self._SESSION_PREFS_KV_KEY, json.dumps(state, ensure_ascii=False), db_path=eff_db)
        return state

    def _match_project_task_ref(self, t_ref: dict[str, Any]) -> dict[str, Any] | None:
        """Resolve a saved {id, task_dir, title} reference against the active project's visible tasks."""
        ref_id = t_ref.get("id")
        ref_dir = str(t_ref.get("task_dir") or "").strip().lower().rstrip("\\/")
        ref_title = str(t_ref.get("title") or "").strip().lower()
        tasks = self._list_active_project_tasks(include_closed=True)
        for t in tasks:
            if ref_id is not None and t.get("id") is not None and int(t["id"]) == int(ref_id):
                return t
            tdir = str(t.get("task_dir") or "").strip().lower().rstrip("\\/")
            if ref_dir and tdir and tdir == ref_dir:
                return t
            if (not ref_dir) and ref_title and str(t.get("title") or "").strip().lower() == ref_title:
                return t
        return None

    def restore_cline_session_prefs(
        self, *, db_path: Path | None = None, restore_layout: bool = True, data_dir: Path | None = None,
    ) -> dict[str, Any]:
        """Restore persisted user settings relevant to the active Cline session (LLM, Task, Right Pane, Mode, Verified Plans)."""
        saved = self._load_cline_session_prefs_dict(db_path=db_path)
        if not saved:
            return {}
        self._restoring_session_prefs = True
        try:
            v_hashes = saved.get("verified_plan_hashes")
            if isinstance(v_hashes, dict):
                self._verified_plan_hashes = {str(k): str(v) for k, v in v_hashes.items() if k and v}

            if "llm_auto" in saved and hasattr(self, "_llm_auto_var"):
                want_auto = bool(saved.get("llm_auto", True))
                valid_nums = {int(s["slot"]) for s in (self._llm_slots or []) if s.get("slot") is not None}
                saved_slots = [
                    int(x) for x in (saved.get("llm_selected_slots") or [])
                    if isinstance(x, (int, str)) and str(x).isdigit() and int(x) in valid_nums
                ]
                if (not want_auto) and saved_slots:
                    self._llm_auto_var.set(False)
                    for k, v in self._llm_sel_vars.items():
                        v.set(int(k) in saved_slots)
                    if len(saved_slots) == 1:
                        self._llm_in_use_slot = int(saved_slots[0])
                else:
                    self._llm_auto_var.set(True)
                    for v in self._llm_sel_vars.values():
                        v.set(False)
                self._update_llm_choice_caption()
                self._refresh_llm_dropdown()

            by_proj = saved.get("active_task_by_project")
            pdir = self.topic_dir_var.get().strip() if hasattr(self, "topic_dir_var") else ""
            pkey = self._norm_path(pdir)
            if isinstance(by_proj, dict) and pkey and isinstance(by_proj.get(pkey), dict):
                matched = self._match_project_task_ref(by_proj[pkey])
                if matched is not None:
                    self._active_task_record = dict(matched)
                    tdir = str(matched.get("task_dir") or "").strip()
                    title = str(matched.get("title") or "").strip()
                    if hasattr(self, "console_task_var"):
                        self.console_task_var.set(title)
                    if tdir or matched.get("id") is not None:
                        loaded = bk.load_task_cline_session(
                            tdir, task_id=matched.get("id"), target_cwd=pdir, data_dir=data_dir,
                            db_path=(db_path if db_path is not None else self._db_path),
                        )
                        sid = str(loaded.get("session_id") or matched.get("cline_session_id") or "").strip()
                        if sid:
                            self._conv_id = sid
                            self._active_task_record["cline_session_id"] = sid
                            mp_path = ""
                            if data_dir is not None:
                                for cand in (
                                    data_dir / "sessions" / sid / f"{sid}.messages.json",
                                    data_dir / "sessions" / sid / f"{sid}.json",
                                ):
                                    if cand.is_file():
                                        mp_path = str(cand)
                                        break
                            if not mp_path or not Path(mp_path).is_file():
                                sess = bk.get_cline_session(session_id=sid, cwd=pdir)
                                mp_path = str((sess or {}).get("messages_path") or "")
                                if sess:
                                    self._synced_stamp = f"{sid}|{sess.get('updated_at', '')}"
                            if mp_path and Path(mp_path).is_file():
                                turns = bk.read_session_turns(mp_path)
                                if turns:
                                    self._chat_turns = list(turns)

            sm = str(saved.get("cline_mode") or "").strip()
            if sm in ("Plan", "Act") and data_dir is None:
                self._set_cline_mode(sm, send_key=False, data_dir=data_dir)
            if "show_thinking" in saved and hasattr(self, "show_thinking_var"):
                self.show_thinking_var.set(bool(saved.get("show_thinking", True)))

            if restore_layout:
                rp_mode = str(saved.get("right_pane_mode") or "Cline Only").strip()
                rp_layout = str(saved.get("right_pane_layout") or "cline_only").strip()
                avail = self._get_available_right_pane_modes()
                if rp_layout in ("split", "workspace_only") and rp_mode in avail and rp_mode != "Cline Only":
                    self.split_ws_mode_var.set(rp_mode)
                    self.set_console_split_mode(rp_layout, launch_workspace=(not self._start_hidden))
                else:
                    self.split_ws_mode_var.set("Cline Only")
                    if getattr(self, "_console_split_mode", "cline_only") != "cline_only":
                        self.set_console_split_mode("cline_only", launch_workspace=False)
                want_col = bool(saved.get("top_panel_collapsed", False))
                if want_col != bool(getattr(self, "_top_panels_hidden", False)):
                    self._toggle_console_top_panels()

            self._refresh_current_plan_state()
            self._sync_verify_plan_btn()
        finally:
            self._restoring_session_prefs = False
        return saved

    def _find_plan_verification_slot(self) -> dict | None:
        """Return best available online Cloud LLM slot, or largest online LAN LLM slot if no Cloud model is available."""
        return pllm.select_plan_verification_slot(list(self._llm_slots or []), self._llm_slot_health_mode)

    def _find_online_cloud_slot(self) -> dict | None:
        """Compatibility wrapper returning the selected plan verification slot."""
        return self._find_plan_verification_slot()

    def _plan_verify_scope_key(self) -> str:
        """Stable key identifying the current Cline session/task scope for tracking verified plan fingerprints."""
        sid = str(getattr(self, "_conv_id", "") or "").strip()
        if sid:
            return f"sess:{sid}"
        pdir = self.topic_dir_var.get().strip() if hasattr(self, "topic_dir_var") else ""
        act_t = getattr(self, "_active_task_record", None) or {}
        tdir = str(act_t.get("task_dir") or "").strip()
        return f"proj:{self._norm_path(pdir)}|task:{self._norm_path(tdir)}"

    def _refresh_current_plan_state(self, turns: list[tuple[str, str]] | None = None) -> str:
        """Compute and cache the fingerprint of the current session's latest Plan outline ('' if none)."""
        eff_turns = list(turns) if turns is not None else list(getattr(self, "_chat_turns", None) or [])
        _req, plan_txt = pllm.extract_latest_plan_outline(eff_turns)
        fp = pllm.compute_plan_fingerprint(plan_txt)
        self._current_plan_hash = fp
        return fp

    def _has_unverified_plan_changes(self) -> bool:
        """Return True strictly when the active session has a substantive plan outline not yet verified."""
        fp = self._refresh_current_plan_state()
        if not fp:
            return False
        verified_fp = str((getattr(self, "_verified_plan_hashes", None) or {}).get(self._plan_verify_scope_key()) or "")
        return fp != verified_fp

    def _sync_verify_plan_btn(self) -> None:
        """Enable 'Verify Plan (LLM *)' ONLY in Plan mode when an online Cloud/LAN model exists AND there are unverified plan changes."""
        btn = getattr(self, "verify_plan_cloud_btn", None)
        if btn is None:
            return
        try:
            if not btn.winfo_exists():
                return
            is_plan = (self.mode_var.get().strip().lower() == "plan") if hasattr(self, "mode_var") else True
            target_s = self._find_plan_verification_slot()
            busy = bool(getattr(self, "_verify_plan_busy", False))
            has_unverified = self._has_unverified_plan_changes()
            cap = f"Verify Plan (LLM {int(target_s['slot'])})" if target_s is not None else "Verify Plan"
            if busy:
                btn.configure(state="disabled", text="Verifying...", bg=BTN_DIS_BG, fg=BTN_DIS_FG, relief="flat", cursor="arrow")
                self._hover_tips[btn] = "Waiting for plan verification..."
            elif is_plan and target_s is not None and has_unverified:
                t_tier = str(target_s.get("tier") or "Cloud").strip()
                t_mdl = str(target_s.get("model") or "").strip()
                btn.configure(state="normal", text=cap, bg=BTN_EN_BG, fg=BTN_EN_FG, activebackground=BTN_EN_ACT, relief="raised", cursor="hand2")
                self._hover_tips[btn] = (
                    f"Ask LLM {target_s['slot']} ({t_tier}: {t_mdl}) to critically verify "
                    "the latest unverified Plan-mode outline (secret-redacted, low-token) before approving Act mode."
                )
            else:
                if target_s is None:
                    reason_tip = "Enable an online Cloud LLM or LAN-hosted LLM to verify plans."
                elif not is_plan:
                    reason_tip = f"Switch to Plan mode to verify a proposed outline with LLM {target_s['slot']} before actioning."
                elif not self._current_plan_hash:
                    reason_tip = "No plan outline yet — ask Cline to propose a plan in Plan mode before verifying."
                else:
                    reason_tip = "Current plan has already been verified — update the plan in Plan mode to verify new changes."
                btn.configure(state="disabled", text=cap, bg=BTN_DIS_BG, fg=BTN_DIS_FG, relief="flat", cursor="arrow")
                self._hover_tips[btn] = reason_tip
        except tk.TclError:
            pass

    def _verify_plan_with_cloud(self) -> bool:
        """Extract the latest Plan-mode outline and send a low-token verification request to the best Cloud (or largest LAN) LLM."""
        if getattr(self, "_verify_plan_busy", False):
            return False
        target_s = self._find_plan_verification_slot()
        if target_s is None:
            self.activity_var.set("No online Cloud or LAN LLM available — enable a Cloud or LAN LLM to verify plans.")
            return False
        wdir = (self.topic_dir_var.get().strip() if hasattr(self, "topic_dir_var") else "") or str(IDE_ROOT)
        turns: list[tuple[str, str]] = []
        try:
            sess = bk.get_cline_session(session_id=self._conv_id, cwd=wdir)
            if sess and sess.get("messages_path"):
                self._conv_id = str(sess.get("session_id") or self._conv_id or "") or None
                turns = bk.read_session_turns(str(sess["messages_path"]))
        except Exception:
            turns = []
        if not turns:
            turns = list(self._chat_turns or [])
        user_req, plan_txt = pllm.extract_latest_plan_outline(turns)
        plan_fp = pllm.compute_plan_fingerprint(plan_txt)
        if not plan_txt or not plan_fp:
            self.activity_var.set("No plan/outline found in the active session yet — ask Cline to propose a plan first.")
            return False
        scope_key = self._plan_verify_scope_key()
        if plan_fp == str((getattr(self, "_verified_plan_hashes", None) or {}).get(scope_key) or ""):
            self._sync_verify_plan_btn()
            self.activity_var.set("Current plan has already been verified — update the plan before verifying again.")
            return False
        self._verify_plan_busy = True
        self._pending_verify_scope_key = scope_key
        self._pending_verify_plan_hash = plan_fp
        self._sync_verify_plan_btn()
        t_tier = str(target_s.get("tier") or "Cloud").strip()
        self.activity_var.set(f"Verifying plan with LLM {target_s['slot']} ({t_tier}: {target_s.get('model', '')})...")
        pname = getattr(self, "_project_name", "") or Path(wdir).name
        ptype = self.platform_var.get().strip() if hasattr(self, "platform_var") else ""
        slot_snap = dict(target_s)

        def _worker() -> None:
            res = pllm.verify_plan_with_cloud_slot(
                slot_snap, user_req, plan_txt,
                project_name=pname, project_type=ptype, vault_path=self._vault_path,
            )
            res["scope_key"] = scope_key
            res.setdefault("plan_hash", plan_fp)
            self._q.put(("cloud_plan_review", res))

        threading.Thread(target=_worker, daemon=True, name="plan-verify").start()
        return True

    def _show_cloud_plan_review_card(self, res: dict) -> None:
        """Render the second-opinion plan critique inline inside the Console and mark the plan hash verified on success."""
        self._verify_plan_busy = False
        if not isinstance(res, dict) or not res.get("ok"):
            self._sync_verify_plan_btn()
            err = str((res or {}).get("error") or "Plan verification failed.")
            self.activity_var.set(f"Plan Verify: {err[:120]}")
            return
        v_hash = str(res.get("plan_hash") or getattr(self, "_pending_verify_plan_hash", "") or self._current_plan_hash).strip()
        v_scope = str(res.get("scope_key") or getattr(self, "_pending_verify_scope_key", "") or self._plan_verify_scope_key()).strip()
        if v_hash and v_scope:
            self._verified_plan_hashes[v_scope] = v_hash
            self.save_cline_session_prefs()
        self._sync_verify_plan_btn()
        verdict = str(res.get("verdict") or "REVISE").upper()
        critique = str(res.get("critique") or "").strip()
        snum = int(res.get("cloud_slot") or 0)
        mdl = str(res.get("cloud_model") or "LLM")
        el_s = float(res.get("elapsed_ms") or 0) / 1000.0
        lbl_src = f"LLM {snum}: {mdl}" if snum else mdl
        self.activity_var.set(f"Plan Review complete ({verdict}, {lbl_src}, {el_s:.1f}s).")
        if self._start_hidden:
            return
        panel = tk.Frame(self._console_inline_host, bg=UI_BG, bd=1, relief="groove")
        hdr = tk.Frame(panel, bg=UI_HDR_BG, bd=1, relief="groove")
        hdr.pack(fill="x")
        v_col = "#1e7a46" if verdict == "APPROVE" else ("#b91c1c" if verdict == "BLOCK" else "#b45309")
        tk.Label(
            hdr, text=f"Plan Verification ({lbl_src}) — Verdict: {verdict}",
            bg=UI_HDR_BG, fg=v_col, font=("Segoe UI", 10, "bold"), anchor="w", padx=10, pady=4,
        ).pack(side="left", fill="x", expand=True)
        txt = tk.Text(panel, wrap="word", font=("Segoe UI", 9), bg="#ffffff", fg="#111827", padx=10, pady=8, relief="flat")
        txt.insert("1.0", critique)
        txt.configure(state="disabled")
        txt.pack(fill="both", expand=True, padx=8, pady=6)
        btns = tk.Frame(panel, bg=UI_BG, padx=8, pady=6)
        btns.pack(fill="x")

        def _send_critique() -> None:
            self._close_console_inline_panel()
            compact = re.sub(r"\s+", " ", critique).strip()[:1600]
            prompt = f"Cloud LLM ({mdl}) second-opinion review of your plan ({verdict}) — please revise the plan to address these points before we switch to Act mode: {compact}"
            if hasattr(self, "cline_embed") and self.cline_embed is not None and self.cline_embed.is_running:
                self.cline_embed.send_prompt_text(prompt, auto_submit=True)
                self.activity_var.set("Sent Cloud critique to Cline — awaiting revised plan.")

        def _approve_act() -> None:
            self._close_console_inline_panel()
            self._set_cline_mode("Act", send_key=True)
            self.activity_var.set("Switched to Act mode after Cloud plan review.")

        tk.Button(btns, text="Send Critique to Cline", command=_send_critique, bg=BTN_EN_BG, fg=BTN_EN_FG, font=("Segoe UI", 9, "bold"), padx=10, pady=3, cursor="hand2").pack(side="left", padx=(0, 8))
        tk.Button(btns, text="Approve -> Switch to Act", command=_approve_act, bg="#d97706", fg="#ffffff", font=("Segoe UI", 9, "bold"), padx=10, pady=3, cursor="hand2").pack(side="left", padx=(0, 8))
        tk.Button(btns, text="Close", command=self._close_console_inline_panel, bg=BTN_EN_BG, fg=BTN_EN_FG, font=("Segoe UI", 9), padx=10, pady=3, cursor="hand2").pack(side="right")
        self._show_console_inline_panel(panel)

    def _on_mode_var_changed(self) -> None:
        if getattr(self, "_syncing_cline_mode", False):
            return
        want_act = (self.mode_var.get().strip().lower() != "plan")
        self._syncing_cline_mode = True
        try:
            if hasattr(self, "cline_mode_act_var") and bool(self.cline_mode_act_var.get()) != want_act:
                self.cline_mode_act_var.set(want_act)
            self._sync_cline_mode_labels()
        finally:
            self._syncing_cline_mode = False

    def _sync_cline_mode_from_disk(self, *, data_dir: Path | None = None, force: bool = False) -> str | None:
        """Keep the Plan/Act slider synced to Cline CLI's actual mode in settings/global-settings.json (e.g. Tab inside TUI)."""
        disk_mode, mt = bk.read_cline_global_mode(data_dir=data_dir)
        if not force and mt <= getattr(self, "_cline_mode_file_mtime", 0.0):
            return None
        self._cline_mode_file_mtime = mt
        if disk_mode not in ("Plan", "Act"):
            return None
        cur = "Plan" if (self.mode_var.get().strip().lower() == "plan") else "Act"
        if disk_mode == cur:
            return disk_mode
        self._syncing_cline_mode = True
        try:
            self.mode_var.set(disk_mode)
            if hasattr(self, "cline_mode_act_var") and bool(self.cline_mode_act_var.get()) != (disk_mode == "Act"):
                self.cline_mode_act_var.set(disk_mode == "Act")
            self._sync_cline_mode_labels()
        finally:
            self._syncing_cline_mode = False
        return disk_mode

    def _set_cline_mode(self, mode: str, *, send_key: bool = True, data_dir: Path | None = None) -> str:
        """Switch Cline between Plan and Act mode, persist in global-settings.json + SQLite, and sync live with Embedded Cline (Tab)."""
        norm = "Plan" if str(mode or "").strip().lower() == "plan" else "Act"
        disk_before, _mt_b = bk.read_cline_global_mode(data_dir=data_dir)
        prev = disk_before if disk_before in ("Plan", "Act") else ("Plan" if (self.mode_var.get().strip().lower() == "plan") else "Act")
        changed = (norm != prev)
        self._syncing_cline_mode = True
        try:
            self.mode_var.set(norm)
            if hasattr(self, "cline_mode_act_var") and bool(self.cline_mode_act_var.get()) != (norm == "Act"):
                self.cline_mode_act_var.set(norm == "Act")
            self._sync_cline_mode_labels()
        finally:
            self._syncing_cline_mode = False
        bk.set_cline_mode(norm, db_path=self._db_path, data_dir=data_dir)
        if data_dir is None:
            self.save_cline_session_prefs()
        _, new_mt = bk.read_cline_global_mode(data_dir=data_dir)
        self._cline_mode_file_mtime = max(float(getattr(self, "_cline_mode_file_mtime", 0.0)), new_mt)
        sent = False
        if send_key and changed and hasattr(self, "cline_embed") and self.cline_embed is not None:
            sent = bool(self.cline_embed.send_toggle_mode_key())
        msg = (
            f"Cline Mode: {norm} ({'read-only planning' if norm == 'Plan' else 'execution enabled'})"
            + (" — synced live with Embedded Cline." if sent else ".")
        )
        if hasattr(self, "help_var"):
            self.help_var.set(msg)
        if hasattr(self, "activity_var"):
            self.activity_var.set(msg)
        return norm

    def _toggle_cline_mode(self) -> None:
        """Handle clicks on the Plan/Act ToggleSwitch."""
        if getattr(self, "_syncing_cline_mode", False):
            return
        norm = "Act" if bool(self.cline_mode_act_var.get()) else "Plan"
        self._set_cline_mode(norm, send_key=True)

    def _get_cline_logs_dir(self) -> Path:
        """Return <Active Project>\\Logs (or <APP_ROOT>\\Logs) for datetime-stamped Cline screen logs."""
        pdir = self.topic_dir_var.get().strip() if hasattr(self, "topic_dir_var") else ""
        base = Path(pdir) if (pdir and Path(pdir).is_dir()) else IDE_ROOT
        logs_dir = base / "Logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        return logs_dir

    def _get_cline_capture_context(self) -> dict[str, str]:
        return {
            "project": self.topic_dir_var.get().strip() if hasattr(self, "topic_dir_var") else "",
            "workspace": self._format_active_workspace_summary(),
            "llm": self._format_active_llm_summary(),
            "llm_statuses": self._format_llm_statuses_summary(),
            "mode": self.mode_var.get().strip() if hasattr(self, "mode_var") else "Act",
        }

    def _resolve_scoped_workspace_info(self) -> dict:
        """Resolve active Workspace + project-scoped services/URL cleanly (shared by header & capture summary)."""
        ptype = (self.platform_var.get().strip() if hasattr(self, "platform_var") else "") or "IT Services"
        ptype_low = ptype.lower()
        is_web_proj = ptype in ("WordPress & Websites", "PHP") or any(
            k in ptype_low for k in ("website", "wordpress", "web app")
        )
        ws: dict | None = None
        child_svcs: list[dict] = []
        pid = None
        try:
            pid = self._active_project_db_id()
            all_ws = bk.list_targets_db(db_path=self._db_path)
            if pid is not None:
                proj_ws = [w for w in all_ws if w.get("project_id") == pid and w.get("target_type") == "computer"]
                if proj_ws:
                    ws = proj_ws[0]
            if ws is None:
                ws = next((w for w in all_ws if w.get("target_type") == "computer" and w.get("is_default")), None)
            if ws is None:
                ws = next((w for w in all_ws if w.get("target_type") == "computer"), None)
            if ws is not None:
                wid = int(ws["id"])
                for w in all_ws:
                    if w.get("parent_workspace_id") != wid or w.get("target_type") not in ("service", "url", "database", "connection"):
                        continue
                    w_pid = w.get("project_id")
                    if pid is not None:
                        if w_pid is not None and int(w_pid) != int(pid):
                            continue
                        if w_pid is None and (not is_web_proj):
                            svc_low = str(w.get("service_app") or w.get("name") or "").lower()
                            if "wordpress" in svc_low or w.get("target_type") == "url":
                                continue
                    elif w_pid is not None:
                        continue
                    child_svcs.append(w)
        except Exception:
            ws, child_svcs = None, []

        svc_names: list[str] = []
        url_val = ""
        ws_host_lbl = ""
        if ws:
            wname = str(ws.get("name") or ws.get("short_name") or "localhost").strip()
            whost = str(ws.get("host") or "127.0.0.1").strip()
            wport = int(ws.get("port") or 0)
            whost_p = f"{whost}:{wport}" if wport > 0 else whost
            ws_host_lbl = f"{wname} ({whost_p})" if wname.lower() != whost.lower() else whost_p
            ws_belongs = (pid is not None and ws.get("project_id") is not None and int(ws["project_id"]) == int(pid))
            ws_svc = str(ws.get("service_app") or "").strip()
            if ws_svc and (ws_belongs or is_web_proj or ("wordpress" not in ws_svc.lower())):
                svc_names.append(f"{ws_svc}:{wport}" if (wport > 0 and f":{wport}" not in ws_svc) else ws_svc)
            ws_uri = str(ws.get("uri_or_path") or "").strip()
            if ws_uri.lower().startswith(("http://", "https://")) and (ws_belongs or is_web_proj):
                url_val = ws_uri
        for cs in child_svcs:
            sn = str(cs.get("service_app") or cs.get("name") or "").strip()
            cp = int(cs.get("port") or 0)
            if sn:
                lbl = f"{sn}:{cp}" if (cp > 0 and f":{cp}" not in sn) else sn
                if lbl not in svc_names:
                    svc_names.append(lbl)
            cu = str(cs.get("uri_or_path") or "").strip()
            if not url_val and cu.lower().startswith(("http://", "https://")):
                url_val = cu
        return {
            "ws": ws, "ptype": ptype, "is_web_proj": is_web_proj,
            "host_label": ws_host_lbl or "localhost (127.0.0.1)",
            "services": svc_names, "url": url_val,
        }

    def _format_active_workspace_summary(self) -> str:
        """Format active Workspace as: <name> (<host/IP>[:port]) | <service/app> | <url> (scoped strictly to active project)."""
        info = self._resolve_scoped_workspace_info()
        if not info["ws"]:
            return "localhost (127.0.0.1)"
        parts = [info["host_label"]]
        if info["services"]:
            parts.append(", ".join(info["services"][:3]))
        if info["url"]:
            parts.append(info["url"])
        return "  |  ".join(parts)

    def _format_active_llm_summary(self) -> str:
        """Always return a concise description of the active LLM currently in use."""
        slot_num = self._resolve_in_use_llm_slot()
        if slot_num is None:
            if not self._llm_slot_states or any(
                self._llm_slot_health_mode(int(s.get("slot") or 0)) == "checking"
                for s in (self._llm_slots or [])
                if s.get("enabled", 1) and (s.get("model") or "").strip()
            ):
                en = sorted(
                    [s for s in (self._llm_slots or []) if s.get("enabled", 1) and (s.get("model") or "").strip()],
                    key=lambda x: int(x.get("slot", 9)),
                )
                if en:
                    s0 = en[0]
                    return f"LLM {s0['slot']}: {(s0.get('name') or '').strip()} ({(s0.get('model') or '').strip()}) [Checking, please wait...]"
            return "None (Offline)"
        sc = next((s for s in (self._llm_slots or []) if int(s["slot"]) == int(slot_num)), None)
        if not sc:
            return f"LLM {slot_num}"
        mdl = (sc.get("model") or "").strip() or "(no model)"
        name = (sc.get("name") or f"LLM {slot_num}").strip()
        return f"LLM {slot_num}: {name} ({mdl})"

    def _format_active_project_header_parts(self) -> dict[str, str]:
        """Return structured Active Project header segments so Browse buttons sit inline next to Folder & Website URL."""
        pdir = self.topic_dir_var.get().strip() if hasattr(self, "topic_dir_var") else ""
        pname = (getattr(self, "_project_name", "") or (Path(pdir).name if pdir else "") or "(No Project Selected)").strip()
        info = self._resolve_scoped_workspace_info()
        proj_seg = f"|  {pname} [{info['ptype']}]"
        if pdir:
            pdir_disp = pdir if Path(pdir).is_dir() else f"{pdir} (Not Found)"
            proj_seg += f"  |  {pdir_disp}"

        host_lbl = str(info.get("host_label") or "localhost (127.0.0.1)").strip()
        svcs = list(info.get("services") or [])
        url_val = str(info.get("url") or "").strip() if info.get("is_web_proj") else ""

        host_parts: list[str] = [host_lbl] if host_lbl else []
        if svcs and not url_val:
            host_parts.append(", ".join(svcs[:3]))
        host_seg = f"|  {'  |  '.join(host_parts)}" if host_parts else ""
        url_seg = f"|  {url_val}" if url_val else ""

        act_t = getattr(self, "_active_task_record", None) or {}
        act_title = str(act_t.get("title") or "").strip()
        task_seg = f"|  Task: {act_title}" if act_title else ""

        full_parts = [p for p in (proj_seg, host_seg, url_seg, task_seg) if p]
        return {
            "proj_seg": proj_seg,
            "host_seg": host_seg,
            "url_val": url_val,
            "url_seg": url_seg,
            "task_seg": task_seg,
            "full_text": "  ".join(full_parts),
        }

    def _format_active_project_header_info(self) -> str:
        """Format full Active Project caption: <Name> [<Type>] | <Root Folder> | <Hostname (IP)> [| <URL or Services>] [| Task: <Title>]."""
        full = self._format_active_project_header_parts()["full_text"]
        return full[3:] if full.startswith("|  ") else full

    def _browse_project_website_url(self) -> bool:
        """Open the active website Project's URL in the system default web browser."""
        url = str(getattr(self, "_active_project_website_url", "") or "").strip()
        if not url.lower().startswith(("http://", "https://")):
            return False
        try:
            webbrowser.open(url)
            if hasattr(self, "activity_var"):
                self.activity_var.set(f"Opened website {url} in default browser.")
            return True
        except Exception as ex:
            if hasattr(self, "activity_var"):
                self.activity_var.set(f"Could not open website {url}: {ex}")
            return False

    def _format_project_root_row(self) -> tuple[str, str, str]:
        """Return (led_color, row_text, tooltip) for the reinstated Project title & root folder row above the LLMs."""
        pdir = self.topic_dir_var.get().strip() if hasattr(self, "topic_dir_var") else ""
        pname = (getattr(self, "_project_name", "") or (Path(pdir).name if pdir else "")).strip()
        if not pdir:
            return (
                "amber",
                "Project: (No Project Selected)  |  Root Folder: (None)",
                "No project folder selected. Click Browse to choose a project root folder.",
            )
        exists = Path(pdir).is_dir()
        col = "green" if exists else "red"
        status_txt = "OK" if exists else "Not Found"
        return (
            col,
            f"Project: {pname}  |  {pdir}  ({status_txt})",
            f"Active Project '{pname}' root folder: {pdir} ({status_txt}). Click Browse to open/change.",
        )

    def _refresh_ctx_header_summary(self) -> None:
        """Keep Active Project inline header segments updated in-place with zero flicker."""
        parts = self._format_active_project_header_parts()
        if hasattr(self, "ctx_proj_info_var") and self.ctx_proj_info_var.get() != parts["proj_seg"]:
            self.ctx_proj_info_var.set(parts["proj_seg"])
        if hasattr(self, "ctx_host_info_var") and self.ctx_host_info_var.get() != parts["host_seg"]:
            self.ctx_host_info_var.set(parts["host_seg"])
        self._active_project_website_url = parts["url_val"]
        if hasattr(self, "ctx_url_var") and self.ctx_url_var.get() != parts["url_val"]:
            self.ctx_url_var.set(parts["url_val"])
        if hasattr(self, "ctx_task_info_var") and self.ctx_task_info_var.get() != parts["task_seg"]:
            self.ctx_task_info_var.set(parts["task_seg"])
        try:
            has_url = bool(parts["url_val"])
            url_sep = getattr(self, "ctx_url_sep_lbl", None)
            url_lbl = getattr(self, "ctx_url_lbl", None)
            url_btn = getattr(self, "_project_url_browse_btn", None)
            task_lbl = getattr(self, "ctx_task_info_lbl", None)
            if url_sep is not None and url_sep.winfo_exists():
                if has_url and not url_sep.winfo_manager():
                    url_sep.pack(side="left", after=self.ctx_host_info_lbl)
                elif (not has_url) and url_sep.winfo_manager():
                    url_sep.pack_forget()
            if url_lbl is not None and url_lbl.winfo_exists():
                if has_url and not url_lbl.winfo_manager():
                    url_lbl.pack(side="left", after=(url_sep if url_sep is not None else self.ctx_host_info_lbl))
                elif (not has_url) and url_lbl.winfo_manager():
                    url_lbl.pack_forget()
                if has_url:
                    self._bind_hover(url_lbl, f"Click to open {parts['url_val']} in your default web browser.")
            if url_btn is not None and url_btn.winfo_exists():
                if has_url and not url_btn.winfo_manager():
                    url_btn.pack(side="left", padx=(2, 4), pady=1, after=url_lbl)
                elif (not has_url) and url_btn.winfo_manager():
                    url_btn.pack_forget()
                if has_url:
                    self._bind_hover(url_btn, f"Open {parts['url_val']} in your default web browser.")
            if task_lbl is not None and task_lbl.winfo_exists():
                has_task = bool(parts["task_seg"])
                if has_task and not task_lbl.winfo_manager():
                    task_lbl.pack(side="left")
                elif (not has_task) and task_lbl.winfo_manager():
                    task_lbl.pack_forget()
        except tk.TclError:
            pass
        if hasattr(self, "ctx_ws_info_var") and self.ctx_ws_info_var.get() != parts["full_text"]:
            self.ctx_ws_info_var.set(parts["full_text"])
        if hasattr(self, "ctx_active_llm_var"):
            llm_s = self._format_active_llm_summary()
            if self.ctx_active_llm_var.get() != llm_s:
                self.ctx_active_llm_var.set(llm_s)
        if hasattr(self, "_refresh_split_bar_state"):
            self._refresh_split_bar_state()
        if hasattr(self, "_sync_composer_llm_readiness"):
            self._sync_composer_llm_readiness()

    def _is_slot_loading_state(self, snum: int, col: str, msg: str) -> bool:
        low = (msg or "").lower()
        if col == "gray" and ("disabled" not in low) and ("removed" not in low):
            return True
        if any(k in low for k in ("loading", "starting", "checking")):
            return True
        busy = str(getattr(self, "_local_llm_toggle_busy", "") or "").lower()
        if busy in ("starting", "verifying"):
            sc = next((s for s in (self._llm_slots or []) if int(s.get("slot") or 0) == int(snum)), None)
            if sc and (str(sc.get("tier") or "").lower() == "local" or "127.0.0.1" in str(sc.get("base_url") or "") or "localhost" in str(sc.get("base_url") or "").lower()):
                return True
        return False

    def _slot_display_server_name(self, slot_num: int | None = None, *, fallback: str = "") -> str:
        """Return the configured friendly server name for slot_num (returns 'LocalLLM' ONLY for managed LocalLLM slots)."""
        slots = sorted((self._llm_slots or []), key=lambda x: int(x.get("slot") or 99))
        target = None
        if slot_num is not None:
            try:
                sn_i = int(slot_num)
                target = next((s for s in slots if int(s.get("slot") or 0) == sn_i), None)
            except (TypeError, ValueError):
                target = None
        if target is None and slots:
            target = next((s for s in slots if s.get("enabled", 1) and (s.get("model") or "").strip()), slots[0])
        if target is None:
            return fallback
        sn = int(target.get("slot") or 0)
        if sn and self._is_local_llm_slot(sn):
            return "LocalLLM"
        nm = str(target.get("name") or "").strip()
        return nm or fallback

    def _offline_llm_action_hint(self, slot_num: int | None = None) -> str:
        """Return an accurate action hint for offline LLMs (says 'turn ON LocalLLM' ONLY if a managed LocalLLM slot is configured)."""
        if slot_num is not None:
            try:
                sn = int(slot_num)
                if self._is_local_llm_slot(sn):
                    return "turn ON LocalLLM"
                nm = self._slot_display_server_name(sn, fallback=f"LLM {sn}")
                return f"start {nm}"
            except (TypeError, ValueError):
                pass
        for s in sorted((self._llm_slots or []), key=lambda x: int(x.get("slot") or 99)):
            sn = int(s.get("slot") or 0)
            if sn and self._is_local_llm_slot(sn):
                return "turn ON LocalLLM"
        nm = self._slot_display_server_name(None, fallback="your LLM server")
        return f"start {nm}"

    def _evaluate_llm_readiness(self, slot_num: int | None = None) -> tuple[bool, str, str]:
        """Return (can_send, badge_text, hint_text) for Cline UI (slot_num=None) or Chat UI (specific slot_num)."""
        if getattr(self, "_closing", False) or (hasattr(self, "_closing_event") and self._closing_event.is_set()):
            return False, "Closing...", "Closing application..."
        states = dict(getattr(self, "_llm_slot_states", {}) or {})
        busy_tok = str(getattr(self, "_local_llm_toggle_busy", "") or "").lower()
        think_st = getattr(self, "_thinking_state", None) or {}
        think_phase = str(think_st.get("phase") or "done").lower()
        if self._start_hidden and (not states) and (not busy_tok) and think_phase in ("done", "warm_ready"):
            return True, "", ""

        def _is_amber_online(msg_txt: str) -> bool:
            low_m = (msg_txt or "").lower()
            if any(k in low_m for k in ("unavailable", "offline", "missing", "not loaded", "could not verify", "no model", "failed", "error", "unreachable")):
                return False
            return ("online" in low_m) or ("ready" in low_m)

        def _check_one(snum: int) -> tuple[bool, bool, str]:
            col, msg = states.get(int(snum), ("gray", "Checking, please wait..."))
            if self._is_slot_loading_state(int(snum), col, msg):
                return False, True, msg or "Checking, please wait..."
            if col == "green":
                return True, False, msg or "Ready"
            if col == "amber" and _is_amber_online(msg):
                return True, False, msg or "Online"
            return False, False, msg or "Offline"

        all_listed = [s for s in (self._llm_slots or []) if s.get("slot") is not None]
        enabled = sorted(
            [s for s in all_listed if s.get("enabled", 1) and (s.get("model") or "").strip()],
            key=lambda x: int(x.get("slot") or 99),
        )
        if not all_listed:
            return False, "LLM Offline", "No LLM servers / models configured \u2014 configure an LLM in Setup."

        if slot_num is not None:
            sc_target = next((s for s in all_listed if int(s.get("slot") or 0) == int(slot_num)), None)
            if sc_target is None or (not (sc_target.get("model") or "").strip()):
                return False, "LLM Offline", f"LLM {slot_num} has no model configured."
            ok, loading, msg = _check_one(int(slot_num))
            if ok:
                return True, "", ""
            if loading:
                b_txt = "Checking..." if "checking" in (msg or "").lower() else "Loading..."
                return False, b_txt, f"LLM {slot_num}: {msg} \u2014 draft freely; Send unlocks once Ready."
            srv_lbl_1 = self._slot_display_server_name(int(slot_num), fallback=f"LLM {slot_num}")
            act_h_1 = self._offline_llm_action_hint(int(slot_num))
            return False, "LLM Offline", f"LLM {slot_num} ({srv_lbl_1}) is offline ({msg}) \u2014 {act_h_1} or select an online LLM."

        # Cline UI: gate Send whenever server/model/context is actively starting, loading, or processing a turn
        if think_phase in ("local_llm_starting", "loading", "warming", "prefill", "thinking", "responding"):
            prog = (self.thinking_progress_var.get().strip() if hasattr(self, "thinking_progress_var") else "") or f"{think_phase.title()}..."
            return False, "Loading...", f"{prog} \u2014 draft & attach files freely; Send unlocks once Ready."

        if not enabled:
            return False, "LLM Offline", f"No LLM server / model is online \u2014 {self._offline_llm_action_hint()} or enable an online LLM."

        is_auto = bool(self._llm_auto_var.get()) if hasattr(self, "_llm_auto_var") else True
        if not is_auto:
            sel_slots = list(self.get_selected_llm_slots()) if hasattr(self, "get_selected_llm_slots") else []
            if not sel_slots:
                return False, "LLM Offline", "No LLM selected \u2014 pick an online LLM in the LLM menu or enable Auto Select."
            any_loading = False
            last_msg = ""
            for sn in sel_slots:
                ok, loading, msg = _check_one(int(sn))
                if ok:
                    return True, "", ""
                any_loading = any_loading or loading
                last_msg = msg
            if any_loading:
                b_txt = "Checking..." if "checking" in (last_msg or "").lower() else "Loading..."
                return False, b_txt, f"Selected LLM: {last_msg} \u2014 draft & attach freely; Send unlocks once Ready."
            sel_hint = self._offline_llm_action_hint(sel_slots[0] if len(sel_slots) == 1 else None)
            return False, "LLM Offline", f"Selected LLM is offline ({last_msg}) \u2014 {sel_hint} or pick an online LLM."

        # If LocalLLM (primary) is actively starting/verifying, wait for it rather than letting a Cloud fallback prematurely unlock Send
        if busy_tok in ("starting", "verifying"):
            return False, "Loading...", "Starting LocalLLM server & loading model \u2014 draft & attach files freely; Send unlocks once Ready."
        # If the primary enabled slot (lowest slot number) is still checking/loading, wait for it
        prim_ok, prim_loading, prim_msg = _check_one(int(enabled[0]["slot"]))
        if prim_loading:
            b_txt = "Checking..." if "checking" in (prim_msg or "").lower() else "Loading..."
            return False, b_txt, f"Primary LLM: {prim_msg} \u2014 draft & attach files freely; Send unlocks once Ready."
        if prim_ok:
            return True, "", ""
        any_loading = False
        last_ld_msg = ""
        for s in enabled[1:]:
            ok, loading, _msg = _check_one(int(s["slot"]))
            if ok:
                return True, "", ""
            if loading:
                any_loading = True
                last_ld_msg = _msg
        if any_loading:
            b_txt = "Checking..." if "checking" in (last_ld_msg or "").lower() else "Loading..."
            return False, b_txt, f"LLM server / model: {last_ld_msg or 'Checking, please wait...'} \u2014 draft & attach files freely; Send unlocks once Ready."
        return False, "LLM Offline", f"No LLM server / model is online \u2014 {self._offline_llm_action_hint()} or enable an online LLM."

    def _send_embedded_cline_input(self) -> bool:
        """Submit the text currently typed in the Embedded Cline console (gated on LLM readiness)."""
        ok_c, _badge_c, hint_c = self._evaluate_llm_readiness(slot_num=None)
        if not ok_c:
            if hasattr(self, "activity_var"):
                self.activity_var.set(hint_c or "LLM is still loading — please wait before sending.")
            return False
        if hasattr(self, "cline_embed") and self.cline_embed is not None:
            return bool(self.cline_embed.submit_current_input())
        return False

    def _sync_composer_llm_readiness(self) -> None:
        """Apply Send-gating to Embedded Cline Send button and NativeChatUIFrame while keeping drafting open."""
        if hasattr(self, "cline_send_btn") and self.cline_send_btn is not None:
            try:
                ok_c, _badge_c, hint_c = self._evaluate_llm_readiness(slot_num=None)
                if ok_c:
                    self.cline_send_btn.configure(
                        state="normal", text="Send \u27a4",
                        fg_color=chat_ui.BG_BTN_PRI, hover_color=chat_ui.BG_BTN_PRI_H,
                        text_color=chat_ui.FG_WHITE, border_width=0,
                    )
                    if hasattr(self, "cline_footer_hint_lbl"):
                        self.cline_footer_hint_lbl.configure(
                            text=getattr(self, "_cline_footer_default_hint", "Enter / Send \u27a4: submit  \u00b7  Shift+Enter: new line"),
                            text_color=chat_ui.FG_HINT,
                        )
                    self._hover_tips[self.cline_send_btn] = (
                        "Submit your typed prompt in Cline (Enter or Send submits; Shift+Enter adds a new line)."
                    )
                else:
                    self.cline_send_btn.configure(
                        state="disabled", text="Send \u27a4",
                        fg_color=chat_ui.BG_BTN_DIS, hover_color=chat_ui.BG_BTN_DIS,
                        text_color=chat_ui.FG_BTN_DIS, text_color_disabled=chat_ui.FG_BTN_DIS,
                        border_width=1, border_color=chat_ui.BORDER_DIS,
                    )
                    if hasattr(self, "cline_footer_hint_lbl"):
                        self.cline_footer_hint_lbl.configure(
                            text=(hint_c or "LLM is loading — Send unlocks automatically once Ready."),
                            text_color=chat_ui.FG_HINT,
                        )
                    self._hover_tips[self.cline_send_btn] = hint_c or "LLM is loading — Send unlocks once Ready."
            except tk.TclError:
                pass
        if hasattr(self, "chat_ui_panel") and self.chat_ui_panel is not None:
            chat_slot = self._simple_chat_slot or self.chat_ui_panel.active_slot_num
            ok_u, badge_u, hint_u = self._evaluate_llm_readiness(slot_num=chat_slot)
            self.chat_ui_panel.set_llm_ready(ok_u, badge=badge_u, hint=hint_u)

    def _update_thinking_progress(self, info: dict) -> None:
        phase = str((info or {}).get("phase") or "done")
        prev_phase = str(getattr(self, "_thinking_state", {}).get("phase") or "done")
        self._thinking_state = dict(info or {"phase": "done"})
        if phase == "done":
            if getattr(self, "_thinking_pulse_job", None) is not None:
                try:
                    self.after_cancel(self._thinking_pulse_job)
                except Exception:
                    pass
                self._thinking_pulse_job = None
            if hasattr(self, "thinking_progress_var"):
                self.thinking_progress_var.set("")
            if hasattr(self, "thinking_progress_lbl"):
                try:
                    self.thinking_progress_lbl.configure(bg=UI_BG, fg="#0c2d57")
                except tk.TclError:
                    pass
            if prev_phase in ("loading", "prefill", "thinking", "responding") and hasattr(self, "cline_embed"):
                self.cline_embed.flush_active_screen_log()
                try:
                    self._snapshot_active_task_cline_session()
                except Exception:
                    pass
            self._sync_composer_llm_readiness()
            return
        if prev_phase == "done" and hasattr(self, "cline_embed"):
            self.cline_embed.trigger_capture_session(reason="turn_start")
        if phase == "loading":
            el_s = max(0, int(round(float(info.get("elapsed_s") or 0.0))))
            mdl_lbl = str(info.get("model") or "").strip()
            short_m = (mdl_lbl[:24] + "...") if len(mdl_lbl) > 27 else mdl_lbl
            if hasattr(self, "thinking_progress_var"):
                self.thinking_progress_var.set(
                    f"Loading {short_m}... ({el_s}s)" if short_m else f"Loading model... ({el_s}s)"
                )
            if hasattr(self, "thinking_progress_lbl"):
                self.thinking_progress_lbl.configure(bg="#fef3c7", fg="#92400e")
            self._sync_composer_llm_readiness()
            if getattr(self, "_thinking_pulse_job", None) is None:
                self._tick_thinking_pulse()
            return
        if phase == "local_llm_starting":
            s_txt = str(info.get("message") or "").strip() or "LocalLLM Starting..."
            if hasattr(self, "thinking_progress_var"):
                self.thinking_progress_var.set(s_txt)
            if hasattr(self, "thinking_progress_lbl"):
                self.thinking_progress_lbl.configure(bg="#e0f2fe", fg="#075985")
            self._sync_composer_llm_readiness()
            return
        if phase == "warming":
            pct_w = int(info.get("pct") or 0)
            rem_w = int(round(float(info.get("est_rem_s") or 0.0)))
            el_w = max(0, int(round(float(info.get("elapsed_s") or 0.0))))
            if pct_w > 0:
                rem_t = f"~{rem_w}s" if rem_w > 0 else "almost ready"
                w_txt = f"Warming context... {pct_w}% ({rem_t})"
            else:
                w_txt = f"Warming context... ({el_w}s)"
            if hasattr(self, "thinking_progress_var"):
                self.thinking_progress_var.set(w_txt)
            if hasattr(self, "thinking_progress_lbl"):
                self.thinking_progress_lbl.configure(bg="#e0f2fe", fg="#075985")
            self._sync_composer_llm_readiness()
            return
        if phase == "warm_ready":
            srv_lbl = str(info.get("server") or "").strip() or self._slot_display_server_name(info.get("slot"), fallback="")
            if hasattr(self, "thinking_progress_var"):
                self.thinking_progress_var.set(f"Context ready ({srv_lbl})" if srv_lbl else "Context ready")
            if hasattr(self, "thinking_progress_lbl"):
                self.thinking_progress_lbl.configure(bg="#dcfce7", fg="#14532d")
            self._sync_composer_llm_readiness()
            try:
                self.after(3500, lambda: self._update_thinking_progress({"phase": "done"}) if str(getattr(self, "_thinking_state", {}).get("phase") or "") == "warm_ready" else None)
            except tk.TclError:
                pass
            return
        if phase == "prefill":
            pct_p = int(info.get("pct") or 0)
            rem_p = int(round(float(info.get("est_rem_s") or 0.0)))
            el_p = max(0, int(round(float(info.get("elapsed_s") or 0.0))))
            tps_p = float(info.get("tps") or 0.0)
            if pct_p > 0:
                rem_txt = f"~{rem_p // 60}m {rem_p % 60:02d}s left" if rem_p >= 60 else (f"~{rem_p}s left" if rem_p > 0 else "almost ready")
                spd_txt = f" \u00b7 {int(round(tps_p))} tok/s" if tps_p >= 1.0 else ""
                lbl_txt = f"Reading context... {pct_p}% ({rem_txt}{spd_txt})"
            else:
                lbl_txt = f"Reading context... ({el_p}s)"
            if hasattr(self, "thinking_progress_var"):
                self.thinking_progress_var.set(lbl_txt)
            if hasattr(self, "thinking_progress_lbl"):
                self.thinking_progress_lbl.configure(bg="#e0e7ff", fg="#1e3a8a")
            self._sync_composer_llm_readiness()
            if getattr(self, "_thinking_pulse_job", None) is None:
                self._tick_thinking_pulse()
            return
        if phase == "responding":
            if getattr(self, "_thinking_pulse_job", None) is not None:
                try:
                    self.after_cancel(self._thinking_pulse_job)
                except Exception:
                    pass
                self._thinking_pulse_job = None
            if hasattr(self, "thinking_progress_var"):
                self.thinking_progress_var.set("Responding...")
            if hasattr(self, "thinking_progress_lbl"):
                self.thinking_progress_lbl.configure(bg="#dcfce7", fg="#14532d")
            self._sync_composer_llm_readiness()
            return
        pct = int(info.get("pct") or 5)
        rem_s = max(1, int(round(float(info.get("est_rem_s") or 1.0))))
        if hasattr(self, "thinking_progress_var"):
            self.thinking_progress_var.set(f"Thinking... {pct}% (~{rem_s}s left)")
        if hasattr(self, "thinking_progress_lbl"):
            self.thinking_progress_lbl.configure(bg="#dbeafe", fg="#0c2d57")
        self._sync_composer_llm_readiness()
        if getattr(self, "_thinking_pulse_job", None) is None:
            self._tick_thinking_pulse()

    def _tick_thinking_pulse(self) -> None:
        self._thinking_pulse_job = None
        cur_phase = str(self._thinking_state.get("phase") or "done")
        if cur_phase not in ("loading", "prefill", "thinking"):
            return
        self._thinking_pulse_on = not self._thinking_pulse_on
        if hasattr(self, "thinking_progress_lbl"):
            try:
                if cur_phase == "loading":
                    self.thinking_progress_lbl.configure(
                        bg="#fef3c7",
                        fg=("#92400e" if self._thinking_pulse_on else "#b45309"),
                    )
                elif cur_phase == "prefill":
                    self.thinking_progress_lbl.configure(
                        bg="#e0e7ff",
                        fg=("#1e3a8a" if self._thinking_pulse_on else "#3730a3"),
                    )
                else:
                    self.thinking_progress_lbl.configure(
                        bg="#dbeafe",
                        fg=("#0c2d57" if self._thinking_pulse_on else "#1e40af"),
                    )
            except tk.TclError:
                pass
        try:
            self._thinking_pulse_job = self.after(420, self._tick_thinking_pulse)
        except tk.TclError:
            pass

    def _sync_embedded_cline_llm(self, *, restart_if_running: bool = False) -> dict | None:
        """Write Hub's active LLM (or in-process Auto-Router proxy) to <APP_ROOT>\\Cline\\data; hot-switch without restarting when already routed via Auto-Router."""
        slot = self._select_preferred_hub_llm_slot()
        if slot is None:
            return None
        use_router = self._use_auto_router_for_cline()
        try:
            if use_router:
                bk.bootstrap_portable_cline_config(
                    self._llm_slots, preferred_slot=slot, vault_path=self._vault_path,
                )
                en_slots = [s for s in (self._llm_slots or []) if s.get("enabled", 1) and (s.get("model") or "").strip()]
                pool_ctx = max((int(bk._effective_slot_context(s) or 32768) for s in en_slots), default=65536)
                bk.activate_auto_router_for_cline(
                    self._auto_router.base_url,
                    data_dir=bk.portable_cline_data_dir(),
                    context_window=pool_ctx,
                )
                if hasattr(self._auto_router, "reset_cooldowns"):
                    self._auto_router.reset_cooldowns()
            else:
                bk.bootstrap_portable_cline_config(
                    self._llm_slots, preferred_slot=slot, vault_path=self._vault_path,
                )
            sn = int(slot.get("slot", 1))
            self._llm_in_use_slot = sn if self._llm_slot_health_mode(sn) == "online" else None
            if hasattr(self, "_sync_llm_in_use_badges"):
                self._sync_llm_in_use_badges()
        except Exception:
            pass
        if (
            restart_if_running
            and not self._start_hidden
            and hasattr(self, "cline_embed")
            and self.cline_embed is not None
            and self.cline_embed.is_running
            and self.agent_var.get() == "Cline"
        ):
            # When Embedded Cline is already talking to the loopback Auto-Router, slot changes take effect
            # immediately on the next turn — preserve the live session with ZERO restart!
            if use_router and getattr(self, "_cline_started_with_router", False):
                if hasattr(self, "activity_var"):
                    if self._llm_auto_var.get():
                        self.activity_var.set("Switched to Auto Select — live Cline session preserved.")
                    else:
                        sn_s = int(slot.get("slot", 1))
                        self.activity_var.set(
                            f"Switched active LLM -> LLM {sn_s}: {slot.get('name', '')} ({slot.get('model', '')}) — live Cline session preserved."
                        )
                return slot
            wdir = self.topic_dir_var.get().strip() or str(IDE_ROOT)
            # Sync live session ID before any fallback restart so Cline resumes the current task instead of opening blank
            try:
                live_sess = bk.get_cline_session(session_id=self._conv_id, cwd=wdir)
                if live_sess and live_sess.get("session_id"):
                    self._conv_id = str(live_sess["session_id"])
            except Exception:
                pass
            self.cline_embed.start(wdir, self._conv_id, force_restart=True)
        return slot

    def _build_embedded_cline_cmd(self, cwd: str, conv_id: str | None = None) -> list[str] | None:
        bin_path = bk.find_agent_cli("Cline")
        if not bin_path:
            return None
        work_dir = cwd if (cwd and Path(cwd).is_dir()) else str(IDE_ROOT)
        slot = self._sync_embedded_cline_llm(restart_if_running=False)
        args = bk.resolve_cline_invocation(bin_path) + bk.portable_cline_cli_args() + ["--tui", "-c", work_dir]
        if getattr(self, "mode_var", None) is not None and self.mode_var.get().strip().lower() == "plan":
            args.append("-p")
        use_router = self._use_auto_router_for_cline()
        self._cline_started_with_router = bool(use_router)
        if use_router:
            args.extend(["-P", "openai-compatible", "-m", bk.AUTO_ROUTER_MODEL_ID])
        elif slot:
            cli_prov = bk.cline_cli_provider_id(slot)
            mdl = (slot.get("model") or "").strip()
            if cli_prov and cli_prov != "unknown":
                args.extend(["-P", cli_prov])
            if mdl and mdl != "unknown":
                args.extend(["-m", mdl])
        if conv_id:
            args.extend(["--id", conv_id])
        return args

    def _get_active_project_type_tokens(self) -> set[str]:
        """Collect normalized lowercase Project Type + matching subcategory tokens for the active Project."""
        toks: set[str] = set()
        ptype = (self.platform_var.get().strip() if hasattr(self, "platform_var") else "").lower()
        if ptype:
            toks.add(ptype)
        try:
            pid = self._active_project_db_id()
            if pid is not None:
                rec = next((p for p in bk.query_projects_db(db_path=self._db_path) if int(p.get("id") or 0) == int(pid)), None)
                if rec:
                    rec_pt = str(rec.get("project_type") or "").strip().lower()
                    if not ptype and rec_pt:
                        toks.add(rec_pt)
                    if (not ptype) or (not rec_pt) or (rec_pt == ptype):
                        for sub in (rec.get("subcategories") or []):
                            if str(sub).strip():
                                toks.add(str(sub).strip().lower())
        except Exception:
            pass
        return toks

    @staticmethod
    def _find_local_python_exe() -> str:
        for cand in (
            IDE_ROOT / "Software" / "Thonny" / "python.exe",
            Path(sys.executable) if (not getattr(sys, "frozen", False)) else Path(),
        ):
            if cand and str(cand) and cand.is_file() and cand.name.lower().startswith("python"):
                return str(cand)
        return shutil.which("python") or shutil.which("python3") or ""

    @staticmethod
    def _find_local_git_bash_exe() -> str:
        if sys.platform != "win32":
            return ""
        gb = bk._hp.resolve_software_path(Path("Git") / "bin" / "bash.exe", IDE_ROOT)
        return str(gb) if gb.is_file() else (shutil.which("bash") or "")

    @staticmethod
    def _has_xampp_installed() -> bool:
        return sys.platform == "win32" and any(Path(p).is_dir() for p in (r"C:\xampp\php", r"C:\xampp\mysql\bin", r"C:\xampp\apache\bin"))

    def _get_available_right_pane_modes(self) -> list[str]:
        """Build strictly Project-Type-, Workspace-, and installed-tooling-aware Right Pane options."""
        modes: list[str] = ["Cline Only", "Task / Issue"]
        info = self._resolve_scoped_workspace_info()
        ws = info.get("ws") or {}
        host = str(ws.get("host") or "127.0.0.1").strip()
        proto = str(ws.get("protocol") or "local").strip().lower()
        os_t = str(ws.get("os_type") or "").strip().lower()
        is_local = bk.hrem.is_localhost(host) or proto == "local"
        joined = " ".join(self._get_active_project_type_tokens())
        pdir = (self.topic_dir_var.get().strip() if hasattr(self, "topic_dir_var") else "") or str(IDE_ROOT)
        act_t = getattr(self, "_active_task_record", None)
        tdir = str(act_t.get("task_dir") or "").strip() if isinstance(act_t, dict) else ""

        if not is_local:
            if proto in ("winrm", "winrm-https", "powershell") or (bk.hrem.is_windows_os(os_t) and proto not in ("ssh", "ssh-dpapi", "ssh-key")):
                modes.append("PowerShell (WinRM)")
            else:
                modes.append("macOS CLI (SSH / tmux)" if ("mac" in os_t or "darwin" in os_t) else "Linux CLI (SSH / tmux)")
                modes.append("Open Interpreter (SSH)")
            if pdir and Path(pdir).is_dir():
                modes.append("Project Folder")
            if tdir and Path(tdir).is_dir():
                modes.append("Task Folder")
            return modes

        if pdir and Path(pdir).is_dir():
            modes.append("Project Folder")
        if tdir and Path(tdir).is_dir():
            modes.append("Task Folder")
        if any(k in joined for k in ("wordpress", "php", "website")) and self._has_xampp_installed():
            modes.append("XAMPP Shell")
        modes.append("PowerShell" if sys.platform == "win32" else "Local Shell (Bash)")
        if any(k in joined for k in ("python", "software application")) and self._find_local_python_exe():
            modes.append("Python REPL")
        if hasattr(bk, "hoi") and bk.hoi.find_local_open_interpreter():
            modes.append("Open Interpreter")
        return modes

    def _is_folder_right_pane_mode(self, mode: str) -> bool:
        return mode in ("Project Folder", "Task Folder")

    def _is_task_right_pane_mode(self, mode: str) -> bool:
        return mode == "Task / Issue"

    def _sync_task_pane_target(self) -> bool:
        if not hasattr(self, "task_pane"):
            return False
        tasks = self._list_active_project_tasks(include_closed=True)
        act_t = getattr(self, "_active_task_record", None)
        self.task_pane.load_tasks(tasks, active_task=(act_t if isinstance(act_t, dict) else None))
        return True

    def _open_task_in_right_pane(self) -> str:
        """Display the current Task / Issue inline editor in the Cline UI Right Pane."""
        if hasattr(self, "split_ws_mode_var"):
            self.split_ws_mode_var.set("Task / Issue")
        cur_layout = getattr(self, "_console_split_mode", "cline_only")
        target = "workspace_only" if cur_layout == "workspace_only" else "split"
        return self.set_console_split_mode(target, launch_workspace=False)

    def _on_right_pane_select_task(self, task_rec: dict) -> None:
        """Activate a Task / Issue selected inside the Right Pane dropdown and load its Cline session."""
        self.activate_task_in_cline(task_rec, confirm_if_busy=True)
        self._sync_task_pane_target()

    def _on_right_pane_save_task(self, payload: dict) -> tuple[bool, str, dict | None]:
        """Persist inline edits made in the Right Pane Task / Issue form to SQLite and disk."""
        title = str(payload.get("title") or "").strip()
        if not title:
            return False, "Title is required.", None
        pdir = self.topic_dir_var.get().strip() if hasattr(self, "topic_dir_var") else str(IDE_ROOT)
        ptype = self.platform_var.get().strip() if hasattr(self, "platform_var") else "IT Services"
        tdir_s = str(payload.get("task_dir") or "").strip()
        tdir = Path(tdir_s) if tdir_s else (Path(pdir) / "Tasks" / re.sub(r'[<>:"/\\|?*]+', "_", title)[:80])
        tdir.mkdir(parents=True, exist_ok=True)
        item_type = str(payload.get("item_type") or "Task").strip() or "Task"
        priority = str(payload.get("priority") or "Medium").strip() or "Medium"
        status = str(payload.get("status") or "Open").strip() or "Open"
        desc = str(payload.get("description") or "").strip()
        comments = str(payload.get("comments") or "").strip()

        disk_json = tdir / "task.json"
        brief: dict[str, Any] = {}
        if disk_json.is_file():
            try:
                loaded = json.loads(disk_json.read_text(encoding="utf-8", errors="replace"))
                if isinstance(loaded, dict):
                    brief = loaded
            except Exception:
                brief = {}
        brief.update({
            "title": title, "item_type": item_type, "priority": priority,
            "status": status, "description": desc, "comments": comments, "check_test": comments,
        })
        with contextlib.suppress(OSError):
            disk_json.write_text(json.dumps(brief, indent=2, ensure_ascii=False), encoding="utf-8")
        task_md = tdir / "task.md"
        if not task_md.is_file():
            md_lines = [f"# {item_type}: {title}", f"- **Status:** {status}", f"- **Priority:** {priority}"]
            if desc:
                md_lines.extend(["", "## Details / Description", desc])
            if comments:
                md_lines.extend(["", "## How to Check / Test", comments])
            with contextlib.suppress(OSError):
                task_md.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

        saved_rec = bk.upsert_task_db(
            pdir, str(tdir), title, ptype,
            description=desc, status=status, comments=comments,
            parent_task_id=payload.get("parent_task_id"),
            item_type=item_type, priority=priority,
            schedule_type=str(payload.get("schedule_type") or "one_off"),
            schedule_cadence=str(payload.get("schedule_cadence") or ""),
            schedule_time=str(payload.get("schedule_time") or ""),
            app_area=str(payload.get("app_area") or ""),
            ui_element=str(payload.get("ui_element") or ""),
            db_path=self._db_path,
        )
        merged = dict(payload)
        if isinstance(saved_rec, dict):
            merged.update(saved_rec)
        merged["task_dir"] = str(tdir)
        self._active_task_record = dict(merged)
        if hasattr(self, "console_task_var"):
            self.console_task_var.set(title)
        self._refresh_ctx_header_summary()
        self._sync_task_pane_target()
        return True, f"Saved {item_type} '{title}'.", merged

    def _open_task_in_project_explorer(self, task_rec: dict | None = None) -> None:
        """Open Project Explorer and select the specified (or active) Task / Issue node."""
        form = self.show_console_setup_form()
        rec = task_rec or getattr(self, "_active_task_record", None) or {}
        if not isinstance(rec, dict) or not rec:
            return
        tid = rec.get("id")
        tdir = str(rec.get("task_dir") or "").strip().lower()
        title = str(rec.get("title") or "").strip().lower()
        target_iid = ""
        for iid, meta in (getattr(form, "_node_meta", None) or {}).items():
            if meta.get("kind") != "task":
                continue
            m_uid = str(meta.get("task_uid") or "")
            if tid is not None and m_uid == f"dbtask_{tid}":
                target_iid = iid
                break
            m_rec = next((t for t in getattr(form, "_tasks", []) if t.get("uid") == m_uid), None)
            if m_rec is not None:
                if tdir and str(m_rec.get("task_dir") or "").strip().lower() == tdir:
                    target_iid = iid
                    break
                if title and str(m_rec.get("title") or "").strip().lower() == title:
                    target_iid = iid
        if target_iid:
            form.select_node(target_iid)

    def _sync_folder_pane_target(self, mode: str) -> bool:
        if not hasattr(self, "folder_pane"):
            return False
        if mode == "Task Folder":
            act_t = getattr(self, "_active_task_record", None)
            tdir = str(act_t.get("task_dir") or "").strip() if isinstance(act_t, dict) else ""
            if tdir and Path(tdir).is_dir():
                return self.folder_pane.set_root(tdir, title_prefix="Task Folder")
        pdir = (self.topic_dir_var.get().strip() if hasattr(self, "topic_dir_var") else "") or str(IDE_ROOT)
        return self.folder_pane.set_root(pdir, title_prefix="Project Folder")

    def _on_workspace_mode_changed(self) -> None:
        """Apply the user's Right Pane selection immediately (Cline Only, Project/Task Folder, or live CLI)."""
        mode = (self.split_ws_mode_var.get().strip() if hasattr(self, "split_ws_mode_var") else "Cline Only")
        if mode == "Cline Only":
            self.set_console_split_mode("cline_only", launch_workspace=False)
            return
        cur_layout = getattr(self, "_console_split_mode", "cline_only")
        self.set_console_split_mode("workspace_only" if cur_layout == "workspace_only" else "split", launch_workspace=True, force_restart_ws=True)

    def _on_split_toggle_expand(self) -> None:
        m = getattr(self, "_console_split_mode", "cline_only")
        self.set_console_split_mode("workspace_only" if m == "split" else "split", launch_workspace=(m == "cline_only"))

    def _build_embedded_workspace_cmd(self, cwd: str, _conv_id: str | None = None) -> list[str] | None:
        """Build embedded target Workspace terminal (Shared Linux tmux/SSH, Open Interpreter, WinRM, XAMPP Shell, Git Bash, or PowerShell)."""
        info = self._resolve_scoped_workspace_info()
        ws = info.get("ws") or {}
        host = str(ws.get("host") or "127.0.0.1").strip()
        proto = str(ws.get("protocol") or "local").strip().lower()
        os_t = str(ws.get("os_type") or "").strip()
        meta = ws.get("metadata") if isinstance(ws.get("metadata"), dict) else {}
        ssh_user = str(ws.get("username") or meta.get("ssh_user") or meta.get("username") or "").strip()
        port = bk.hrem.resolve_port(proto, ws.get("port"))
        mode = (self.split_ws_mode_var.get().strip() if hasattr(self, "split_ws_mode_var") else "Auto (tmux / Shell)")
        work_dir = cwd if (cwd and Path(cwd).is_dir()) else str(IDE_ROOT)

        if bk.hrem.is_localhost(host) or proto == "local":
            if mode == "Open Interpreter":
                oi_exe = bk.hoi.find_local_open_interpreter() if hasattr(bk, "hoi") else ""
                if oi_exe:
                    return [oi_exe]
            if mode == "Python REPL":
                py_exe = self._find_local_python_exe()
                if py_exe:
                    return [py_exe, "-i"]
            if mode == "Git Bash" and sys.platform == "win32":
                gb = self._find_local_git_bash_exe()
                if gb:
                    return [gb, "--login", "-i"]
            if mode == "XAMPP Shell" and sys.platform == "win32":
                safe_d = work_dir.replace("'", "''")
                wp_dir = str(IDE_ROOT / "Software" / "WP-CLI").replace("'", "''")
                x_cmd = (
                    f"$p = @('C:\\xampp\\php','C:\\xampp\\mysql\\bin','C:\\xampp\\apache\\bin','{wp_dir}') | Where-Object {{ Test-Path $_ }}; "
                    "if ($p) { $env:PATH = ($p -join ';') + ';' + $env:PATH }; "
                    f"Set-Location -LiteralPath '{safe_d}'; Write-Host 'XAMPP Shell ready (php, mysql, apache, wp on PATH)' -ForegroundColor Cyan"
                )
                return ["powershell.exe", "-NoProfile", "-NoExit", "-Command", x_cmd]
            if sys.platform == "win32":
                safe_d = work_dir.replace("'", "''")
                return ["powershell.exe", "-NoProfile", "-NoExit", "-Command", f"Set-Location -LiteralPath '{safe_d}'"]
            return ["bash"]
        if mode == "PowerShell (WinRM)" or proto in ("winrm", "winrm-https", "powershell") or (bk.hrem.is_windows_os(os_t) and proto not in ("ssh", "ssh-dpapi", "ssh-key")):
            safe_h = host.replace("'", "''")
            ps_cmd = f"Enter-PSSession -ComputerName '{safe_h}'"
            if port and port not in (5985, 5986):
                ps_cmd += f" -Port {port}"
            if proto == "winrm-https" or port == 5986:
                ps_cmd += " -UseSSL"
            return ["powershell.exe", "-NoProfile", "-NoExit", "-Command", ps_cmd]
        ssh_exe = bk.hrem.find_ssh_exe(IDE_ROOT)
        target_spec = f"{ssh_user}@{host}" if (ssh_user and "@" not in host) else host
        args = [ssh_exe, "-t", "-o", "ConnectTimeout=10"]
        if port and port != 22:
            args.extend(["-p", str(port)])
        if mode in ("Open Interpreter (SSH)", "Open Interpreter"):
            args.extend([target_spec, "command -v interpreter >/dev/null 2>&1 && exec interpreter || { echo 'Open Interpreter not installed on target'; exec ${SHELL:-/bin/bash} -l; }"])
        else:
            # Attach to shared 'ai-primer' tmux session so User + Cline (remote_tmux_send/capture) share one live terminal!
            args.extend([target_spec, "command -v tmux >/dev/null 2>&1 && exec tmux new-session -A -s ai-primer || exec ${SHELL:-/bin/bash} -l"])
        return args

    def _sync_split_overlays(self) -> None:
        for emb_attr in ("cline_embed", "workspace_embed"):
            emb = getattr(self, emb_attr, None)
            if emb is not None:
                try:
                    emb._sync_overlay(force=True)
                except Exception:
                    pass

    def _refresh_split_bar_state(self) -> None:
        if not hasattr(self, "split_ws_var"):
            return
        info = self._resolve_scoped_workspace_info()
        ws = info.get("ws") or {}
        ws_name = str(ws.get("name") or "localhost").strip()
        host = str(ws.get("host") or "127.0.0.1").strip()
        os_t = str(ws.get("os_type") or "").strip()
        lbl = f"Workspace: {ws_name} ({host})" if host else f"Workspace: {ws_name}"
        if self.split_ws_var.get() != lbl:
            self.split_ws_var.set(lbl)

        if hasattr(self, "split_task_var"):
            act_t = getattr(self, "_active_task_record", None) or {}
            t_title = str(act_t.get("title") or "").strip()
            t_type = str(act_t.get("item_type") or "").strip()
            if t_title:
                short_t = (t_title[:46] + "\u2026") if len(t_title) > 47 else t_title
                t_disp = f"Task: {short_t}" + (f" [{t_type}]" if t_type and t_type.lower() != "task" else "")
                t_fg = "#0c2d57"
                t_tip = f"Active {t_type or 'Task'}: {t_title} — click to display/edit in the Right Pane."
            else:
                t_disp = "Task: (General Session)"
                t_fg = "#475569"
                t_tip = "No specific Task / Issue selected (general Cline session). Click to pick or edit one in the Right Pane."
            if self.split_task_var.get() != t_disp:
                self.split_task_var.set(t_disp)
            if hasattr(self, "split_task_lbl") and self.split_task_lbl.winfo_exists():
                try:
                    self.split_task_lbl.configure(fg=t_fg)
                    self._bind_hover(self.split_task_lbl, t_tip)
                except tk.TclError:
                    pass

        avail = self._get_available_right_pane_modes()
        if hasattr(self, "split_ws_mode_cb") and self.split_ws_mode_cb.winfo_exists():
            try:
                self.split_ws_mode_cb.configure(values=tuple(avail))
            except tk.TclError:
                pass
        cur_sel = self.split_ws_mode_var.get().strip() if hasattr(self, "split_ws_mode_var") else "Cline Only"
        m = getattr(self, "_console_split_mode", "cline_only")
        if m == "cline_only":
            if cur_sel != "Cline Only":
                self.split_ws_mode_var.set("Cline Only")
        elif cur_sel not in avail or cur_sel == "Cline Only":
            fallback = avail[1] if len(avail) > 1 else "Cline Only"
            self.split_ws_mode_var.set(fallback)
            if fallback == "Cline Only":
                self.set_console_split_mode("cline_only", launch_workspace=False)
                return
        elif self._is_folder_right_pane_mode(cur_sel):
            self._sync_folder_pane_target(cur_sel)
        elif self._is_task_right_pane_mode(cur_sel):
            if hasattr(self, "task_pane") and not self.task_pane.is_dirty():
                self._sync_task_pane_target()

        is_rdp_ok = (not bk.hrem.is_localhost(host)) and ("network" not in os_t.lower())
        try:
            for b in (getattr(self, "split_close_btn", None), getattr(self, "split_expand_btn", None), getattr(self, "split_ws_rdp_btn", None)):
                if b is not None and b.winfo_exists() and b.winfo_manager():
                    b.pack_forget()
            if m != "cline_only":
                if hasattr(self, "split_close_btn") and self.split_close_btn.winfo_exists():
                    self.split_close_btn.pack(side="right", padx=(2, 4), pady=1, before=self.split_ws_mode_cb)
                if hasattr(self, "split_expand_btn") and self.split_expand_btn.winfo_exists():
                    self.split_expand_btn.configure(text=("\u25eb Split" if m == "workspace_only" else "\u2922 Full"))
                    self.split_expand_btn.pack(side="right", padx=(2, 2), pady=1, before=self.split_ws_mode_cb)
            if is_rdp_ok and hasattr(self, "split_ws_rdp_btn") and self.split_ws_rdp_btn.winfo_exists():
                self._set_btn_state(self.split_ws_rdp_btn, "normal", tip=f"Launch Remote Desktop (mstsc.exe) for {host}.")
                self.split_ws_rdp_btn.pack(side="right", padx=(2, 2), pady=1, before=self.split_ws_mode_cb)
        except tk.TclError:
            pass

    def _launch_active_workspace_rdp(self) -> tuple[bool, str]:
        info = self._resolve_scoped_workspace_info()
        ws = info.get("ws") or {}
        ok, msg = bk.open_remote_session(
            str(ws.get("host") or ""), os_type=str(ws.get("os_type") or ""),
            protocol="rdp", port=ws.get("port") or 3389, kind="rdp", app_root=IDE_ROOT,
        )
        if hasattr(self, "activity_var"):
            self.activity_var.set(msg)
        return ok, msg

    def set_console_split_mode(self, mode: str, *, launch_workspace: bool = True, force_restart_ws: bool = False) -> str:
        """Switch Console split between 'cline_only', 'split' (side-by-side with slider), and 'workspace_only'."""
        m = mode if mode in ("cline_only", "split", "workspace_only") else "cline_only"
        self._console_split_mode = m
        if not hasattr(self, "console_split"):
            return m
        avail = self._get_available_right_pane_modes()
        cur_sel = self.split_ws_mode_var.get().strip() if hasattr(self, "split_ws_mode_var") else "Cline Only"
        if m == "cline_only":
            self.split_ws_mode_var.set("Cline Only")
        elif cur_sel == "Cline Only" or cur_sel not in avail:
            cur_sel = avail[1] if len(avail) > 1 else "Cline Only"
            self.split_ws_mode_var.set(cur_sel)
            if cur_sel == "Cline Only":
                m = "cline_only"
                self._console_split_mode = m

        for p in list(self.console_split.panes()):
            try:
                self.console_split.forget(p)
            except tk.TclError:
                pass
        if m in ("cline_only", "split"):
            self.console_split.add(self.cline_embed, minsize=0, stretch="always")
        if m in ("split", "workspace_only"):
            if self._is_task_right_pane_mode(cur_sel):
                self._sync_task_pane_target()
                self.console_split.add(self.task_pane, minsize=0, stretch="always")
            elif self._is_folder_right_pane_mode(cur_sel):
                self._sync_folder_pane_target(cur_sel)
                self.console_split.add(self.folder_pane, minsize=0, stretch="always")
            else:
                self.console_split.add(self.workspace_embed, minsize=0, stretch="always")
                if launch_workspace and not self._start_hidden:
                    self.workspace_embed.start(self.topic_dir_var.get().strip() or str(IDE_ROOT), None, force_restart=force_restart_ws)
        if m == "split":
            def _place_mid() -> None:
                try:
                    tot_w = int(self.console_split.winfo_width())
                    if tot_w > 120:
                        self.console_split.sash_place(0, int(tot_w * 0.55), 0)
                    self._sync_split_overlays()
                except Exception:
                    pass
            try:
                self.after_idle(_place_mid)
            except tk.TclError:
                pass
        self._refresh_split_bar_state()
        self._sync_split_overlays()
        self.save_cline_session_prefs()
        return m

    def _pro_fetch_models_adapter(self, provider: str, base_url: str, api_key: str = "", *, timeout: float = 4.0) -> tuple[bool, list[str], str]:
        slot = {"slot": 1, "provider": (provider or "openai").strip().lower(), "base_url": (base_url or "").strip(), "name": "Console Setup"}
        try:
            mdls = bk.fetch_slot_models(slot, api_key=api_key, vault_path=self._vault_path, timeout=timeout)
            return (True, mdls, f"Loaded {len(mdls)} model(s).") if mdls else (False, [], "No models reported by server.")
        except Exception as ex:
            return False, [], str(ex)[:100]

    def _build_pro_setup_initial_state(self) -> dict:
        slots = [s for s in (self._llm_slots or []) if s.get("enabled", 1) and (s.get("model") or "").strip()]
        s1 = slots[0] if slots else ((self._llm_slots or [{}])[0])
        prov = str(s1.get("provider") or "openai")
        s_num = int(s1.get("slot") or 1)
        api_k = bk.get_llm_slot_api_key(s_num, prov, vault_path=self._vault_path, server_name=str(s1.get("name") or "")) or ""
        pdir = self.topic_dir_var.get().strip() if hasattr(self, "topic_dir_var") else ""
        pname = Path(pdir).name if (pdir and Path(pdir).is_dir()) else ""
        ptype = self.platform_var.get().strip() if hasattr(self, "platform_var") else "IT Services"
        is_web_proj = ptype in ("WordPress & Websites", "PHP") or any(k in ptype.lower() for k in ("website", "wordpress", "web app"))
        active_proj_db_id: int | None = None
        if pdir:
            with contextlib.suppress(Exception):
                p_res_pre = str(Path(pdir).resolve()).lower()
                for pr_pre in bk.query_projects_db(db_path=self._db_path):
                    if str(Path(str(pr_pre.get("folder_path") or "")).resolve()).lower() == p_res_pre:
                        active_proj_db_id = int(pr_pre["id"])
                        break
        all_targets = bk.list_targets_db(db_path=self._db_path)
        comps = [t for t in all_targets if str(t.get("target_type") or "") == "computer"]
        c0 = next((w for w in comps if active_proj_db_id is not None and w.get("project_id") == active_proj_db_id), None)
        if c0 is None:
            c0 = next((w for w in comps if w.get("is_default")), comps[0] if comps else {})
        c0_conns, c0_svcs, c0_flds = [], [], []
        if c0.get("id"):
            for ch in bk.list_targets_db(parent_target_id=int(c0["id"]), db_path=self._db_path):
                ch_tt = str(ch.get("target_type") or "").lower()
                ch_pid = ch.get("project_id")
                if active_proj_db_id is not None and ch_pid is not None and int(ch_pid) != int(active_proj_db_id):
                    continue
                if ch_tt == "folder":
                    if ch.get("uri_or_path"):
                        c0_flds.append(str(ch["uri_or_path"]))
                elif ch_tt == "connection":
                    c0_conns.append({
                        "db_id": int(ch["id"]),
                        "name": str(ch.get("name") or ch.get("service_app") or ""),
                        "protocol": str(ch.get("protocol") or "local"),
                        "port": int(ch.get("port") or 0),
                    })
                else:
                    if ch_pid is None and (not is_web_proj):
                        svc_low = str(ch.get("service_app") or ch.get("name") or "").lower()
                        if "wordpress" in svc_low or ch_tt == "url":
                            continue
                    c0_svcs.append({"name": str(ch.get("service_app") or ch.get("name") or ""), "description": str(ch.get("name") or ""), "port": int(ch.get("port") or 0)})
            c0_conns = hpb.normalize_connection_entries(c0_conns)
        # Load Project-attached folders from SQLite workspaces (target_type='folder', parent_workspace_id IS NULL, project_id=active_proj_db_id)
        db_proj_flds: list[str] = []
        db_task_flds: dict[int, list[str]] = {}
        for t_row in all_targets:
            if str(t_row.get("target_type") or "").lower() != "folder" or t_row.get("parent_workspace_id") is not None:
                continue
            fpath_r = str(t_row.get("uri_or_path") or "").strip()
            if not fpath_r:
                continue
            t_meta: dict[str, Any] = {}
            with contextlib.suppress(Exception):
                parsed_m = json.loads(str(t_row.get("metadata_json") or "{}"))
                if isinstance(parsed_m, dict):
                    t_meta = parsed_m
            if t_meta.get("task_id") is not None:
                with contextlib.suppress(TypeError, ValueError):
                    db_task_flds.setdefault(int(t_meta["task_id"]), []).append(fpath_r)
            elif active_proj_db_id is not None and t_row.get("project_id") == active_proj_db_id:
                db_proj_flds.append(fpath_r)
        ttitle = ""
        if hasattr(self, "console_task_var"):
            tv = self.console_task_var.get().strip()
            if tv and not tv.startswith("(") and tv != "All Tasks":
                ttitle = tv
        db_tasks: list[dict] = []
        active_proj_db_id: int | None = None
        active_gh_url = ""
        active_gh_dir = ""
        active_subcats: list[str] = []
        active_scope = ""
        active_standalone = False
        active_ide = ""
        if pdir:
            try:
                p_res = str(Path(pdir).resolve()).lower()
                for pr in bk.query_projects_db(db_path=self._db_path):
                    if str(Path(str(pr.get("folder_path") or "")).resolve()).lower() == p_res:
                        active_proj_db_id = int(pr["id"])
                        active_gh_url = str(pr.get("github_repo_url") or "")
                        active_gh_dir = str(pr.get("github_local_dir") or "")
                        active_scope = str(pr.get("scope_description") or "")
                        active_standalone = bool(pr.get("is_standalone_app") or 0)
                        active_ide = str(pr.get("preferred_ide") or "")
                        try:
                            raw_sc = json.loads(str(pr.get("subcategories_json") or "[]"))
                            if isinstance(raw_sc, list):
                                active_subcats = [str(x).strip() for x in raw_sc if str(x).strip()]
                        except Exception:
                            active_subcats = []
                        for idx_t, t in enumerate(pr.get("tasks") or []):
                            tdir_s = str(t.get("task_dir") or "")
                            saved_fields: dict = {}
                            saved_folders: list[str] = []
                            tpl_title = ""
                            saved_pkind = ""
                            saved_piid = ""
                            if tdir_s:
                                tj = Path(tdir_s) / "task.json"
                                if tj.is_file():
                                    try:
                                        tdoc = json.loads(tj.read_text(encoding="utf-8-sig"))
                                        if isinstance(tdoc, dict):
                                            saved_fields = dict(tdoc.get("fields") or {})
                                            saved_folders = list(tdoc.get("folders") or [])
                                            tpl_title = str(tdoc.get("template_title") or "")
                                            saved_pkind = str(tdoc.get("parent_kind") or "")
                                            saved_piid = str(tdoc.get("parent_iid") or "")
                                    except Exception:
                                        pass
                            p_tid = t.get("parent_task_id")
                            if p_tid:
                                eff_pk, eff_pi = "task", f"dbtask_{p_tid}"
                            elif saved_pkind == "workspace" or saved_piid == "workspace":
                                eff_pk, eff_pi = "workspace", "workspace"
                            else:
                                eff_pk, eff_pi = "project", "project"
                            db_tasks.append({
                                "uid": f"dbtask_{t['id']}",
                                "db_id": int(t["id"]),
                                "title": str(t.get("title") or f"Task #{idx_t + 1}"),
                                "item_type": str(t.get("item_type") or "Task"),
                                "priority": str(t.get("priority") or "Medium"),
                                "schedule_type": str(t.get("schedule_type") or "one_off"),
                                "schedule_cadence": str(t.get("schedule_cadence") or ""),
                                "schedule_time": str(t.get("schedule_time") or ""),
                                "status": str(t.get("status") or "Open"),
                                "app_area": str(t.get("app_area") or ""),
                                "ui_element": str(t.get("ui_element") or ""),
                                "description": str(t.get("description") or ""),
                                "comments": str(t.get("comments") or ""),
                                "created_date": str(t.get("created_date") or ""),
                                "actual_date": str(t.get("actual_date") or ""),
                                "template_title": tpl_title,
                                "parent_kind": eff_pk,
                                "parent_iid": eff_pi,
                                "parent_task_id": p_tid,
                                "workspace_id": t.get("workspace_id"),
                                "task_dir": tdir_s,
                                "folders": list(dict.fromkeys(list(db_task_flds.get(int(t["id"]), [])) + saved_folders)),
                                "fields": saved_fields,
                                "hidden": False,
                            })
                        break
            except Exception:
                db_tasks = []
        # System Administrator cross-project Issue aggregation: when running AI_Primer_Agent.exe from its install folder,
        # surface ALL 'Issue' records across every project in the DB so admins see every issue in one place.
        if not _hp.is_shortcut_work_root():
            try:
                seen_issue_dirs = {str(x.get("task_dir") or "").lower() for x in db_tasks if x.get("task_dir")}
                seen_issue_ids = {int(x["db_id"]) for x in db_tasks if x.get("db_id") is not None}
                for pr_all in bk.query_projects_db(db_path=self._db_path):
                    pr_nm = str(pr_all.get("title") or Path(str(pr_all.get("folder_path") or "")).name or "Project").strip()
                    for t_all in (pr_all.get("tasks") or []):
                        if str(t_all.get("item_type") or "").strip() != "Issue":
                            continue
                        tid_a = int(t_all["id"])
                        tdir_a = str(t_all.get("task_dir") or "")
                        if tid_a in seen_issue_ids or (tdir_a and tdir_a.lower() in seen_issue_dirs):
                            continue
                        seen_issue_ids.add(tid_a)
                        if tdir_a:
                            seen_issue_dirs.add(tdir_a.lower())
                        raw_t_a = str(t_all.get("title") or f"Issue #{tid_a}")
                        disp_t_a = raw_t_a if raw_t_a.startswith("[") else f"[{pr_nm}] {raw_t_a}"
                        db_tasks.append({
                            "uid": f"dbtask_{tid_a}",
                            "db_id": tid_a,
                            "title": disp_t_a,
                            "item_type": "Issue",
                            "priority": str(t_all.get("priority") or "High"),
                            "schedule_type": "one_off",
                            "schedule_cadence": "",
                            "schedule_time": "",
                            "status": str(t_all.get("status") or "Open"),
                            "app_area": str(t_all.get("app_area") or ""),
                            "ui_element": str(t_all.get("ui_element") or pr_nm),
                            "description": str(t_all.get("description") or ""),
                            "comments": str(t_all.get("comments") or ""),
                            "created_date": str(t_all.get("created_date") or ""),
                            "actual_date": str(t_all.get("actual_date") or ""),
                            "template_title": "",
                            "parent_kind": "project",
                            "parent_iid": "project",
                            "parent_task_id": None,
                            "workspace_id": t_all.get("workspace_id"),
                            "task_dir": tdir_a,
                            "folders": [str(pr_all.get("folder_path") or "")] if pr_all.get("folder_path") else [],
                            "fields": {},
                            "hidden": False,
                        })
            except Exception:
                pass
        # Also include any non-deleted records from the enhancements table under their exact parent
        try:
            known_task_uids = {t["uid"] for t in db_tasks}
            enh_rows = bk.list_enhancements(project_id=active_proj_db_id, db_path=self._db_path) if active_proj_db_id is not None else []
            for er in enh_rows:
                etid = er.get("task_id")
                p_iid = f"dbtask_{int(etid)}" if (etid and f"dbtask_{int(etid)}" in known_task_uids) else "project"
                p_kind = "task" if p_iid != "project" else "project"
                db_tasks.append({
                    "uid": f"dbenh_{er['id']}",
                    "db_id": None,
                    "enh_id": int(er["id"]),
                    "title": str(er.get("title") or f"Item #{er['id']}"),
                    "item_type": str(er.get("request_type") or "Error Report"),
                    "priority": str(er.get("priority") or "Medium"),
                    "status": str(er.get("status") or "Open"),
                    "app_area": str(er.get("app_area") or ""),
                    "ui_element": str(er.get("ui_element") or ""),
                    "description": str(er.get("description") or ""),
                    "comments": str(er.get("notes") or ""),
                    "created_date": bk.db.format_ts(er.get("created_at")),
                    "actual_date": bk.db.format_ts(er.get("closed_at")),
                    "template_title": "",
                    "parent_kind": p_kind,
                    "parent_iid": p_iid,
                    "parent_task_id": int(etid) if p_kind == "task" else None,
                    "workspace_id": er.get("workspace_id"),
                    "task_dir": "",
                    "folders": [],
                    "fields": {},
                    "hidden": False,
                })
        except Exception:
            pass
        subprojects: list[dict] = []
        if active_proj_db_id is not None:
            try:
                subprojects = [
                    {
                        "id": int(sp["id"]), "title": str(sp.get("title") or "Sub-Project"),
                        "platform": str(sp.get("platform") or "IT Services"),
                        "folder_path": str(sp.get("folder_path") or ""),
                    }
                    for sp in bk.query_projects_db(db_path=self._db_path)
                    if str(sp.get("status") or "").lower() not in ("deleted", "removed") and sp.get("parent_project_id") is not None
                    and int(sp["parent_project_id"]) == int(active_proj_db_id)
                ]
            except Exception:
                subprojects = []
        has_task = bool(ttitle) or bool(db_tasks)
        c0_os = str(c0.get("os_type") or bk.detect_host_os_label())
        if c0_os.strip().lower() == "windows" and not hpb.is_remote_workspace_host(str(c0.get("host") or ""), str(c0.get("protocol") or "local")):
            c0_os = bk.detect_host_os_label()
        merged_proj_flds: list[str] = []
        seen_pf: set[str] = set()
        for f_cand in list(db_proj_flds) + list(getattr(self, "_extra_folders", []) or []):
            fc = str(f_cand or "").strip()
            fk = fc.lower().rstrip("\\/")
            if fc and fk not in seen_pf:
                seen_pf.add(fk)
                merged_proj_flds.append(fc)
                if active_proj_db_id is not None and fc not in db_proj_flds:
                    with contextlib.suppress(Exception):
                        bk.upsert_child_folder_db(None, fc, project_id=active_proj_db_id, db_path=self._db_path)
        return {
            "llm": {"provider": prov, "base_url": str(s1.get("base_url") or "http://127.0.0.1:11438/v1"), "model": str(s1.get("model") or ""), "api_key": api_k},
            "workspace": {
                "name": str(c0.get("name") or "localhost"), "host": str(c0.get("host") or "127.0.0.1"),
                "os_type": c0_os, "protocol": str(c0.get("protocol") or "local"),
                "port": int(c0.get("port") or 0), "url": str(c0.get("uri_or_path") or ""),
                "connections": c0_conns, "services": c0_svcs, "folders": c0_flds,
            },
            "project": {
                "name": pname, "project_type": ptype, "folder": pdir,
                "subcategories": active_subcats,
                "scope_description": active_scope,
                "is_standalone_app": active_standalone,
                "preferred_ide": active_ide,
                "extra_folders": merged_proj_flds,
                "github_repo_url": active_gh_url,
                "github_local_dir": active_gh_dir,
                "fields": {},
            },
            "subprojects": subprojects,
            "task": {"title": ttitle, "fields": {}, "folders": []},
            "tasks": db_tasks,
            "verified": {"llm": bool(slots), "workspace": bool(c0), "project": bool(pdir and Path(pdir).is_dir()), "task": bool(has_task)},
        }

    def _pro_verify_llm_cb(self, llm_data: dict, api_key: str) -> tuple[bool, str]:
        prov = (llm_data.get("provider") or "openai").strip().lower()
        url = (llm_data.get("base_url") or "").strip()
        mdl = (llm_data.get("model") or "").strip()
        ok_p, mdls, pmsg = self._pro_fetch_models_adapter(prov, url, api_key, timeout=3.5)
        if not ok_p:
            return False, pmsg
        if mdls and mdl not in mdls:
            return False, f"Model '{mdl}' not reported by server ({len(mdls)} available)."
        tier = "Cloud" if prov == "gemini" else ("Local" if ("127.0.0.1" in url or "localhost" in url) else "LAN")
        self._apply_console_llm_change(1, f"{tier} LLM", tier, prov, url, mdl, api_key)
        return True, f"Verified & Saved to Slot 1 ({prov} / {mdl})"

    def _pro_verify_workspace_cb(self, ws_data: dict) -> tuple[bool, str]:
        norm_conns = hpb.normalize_connection_entries(ws_data.get("connections") or [])
        norm_svcs = hpb.normalize_service_entries(ws_data.get("services") or [])
        norm_flds = [str(f).strip() for f in (ws_data.get("folders") or []) if str(f).strip()]
        comp = bk.upsert_target_db(
            "computer", ws_data["name"], host=ws_data["host"],
            port=int(ws_data.get("port") or 0) or None, protocol=ws_data.get("protocol") or "local",
            os_type=ws_data.get("os_type") or bk.detect_host_os_label(),
            uri_or_path=ws_data.get("url") or "",
            metadata={},
            db_path=self._db_path,
        )
        cid = int(comp["id"])
        active_conn_keys: set[tuple[str, int]] = set()
        for conn in norm_conns:
            cport = int(conn.get("port") or 0)
            active_conn_keys.add((str(conn["name"]).strip().lower(), cport))
            bk.upsert_child_service_db(
                cid, conn["name"], target_type="connection", service_app=conn["name"],
                port=(cport or None), protocol=conn.get("protocol") or "local",
                db_path=self._db_path,
            )
        active_svc_keys: set[tuple[str, int]] = set()
        for svc in norm_svcs:
            sport = int(svc.get("port") or 0)
            active_svc_keys.add((str(svc["name"]).strip().lower(), sport))
            bk.upsert_child_service_db(
                cid, svc.get("description") or svc["name"], service_app=svc["name"],
                port=(sport or None), protocol="tcp", db_path=self._db_path,
            )
        active_fld_keys: set[str] = set()
        for fld in norm_flds:
            active_fld_keys.add(fld.lower().rstrip("\\/"))
            bk.upsert_child_folder_db(cid, fld, db_path=self._db_path)
        # Reconcile removed child connection/folder rows so DB stays the single source of truth
        for ch in bk.list_targets_db(parent_target_id=cid, db_path=self._db_path):
            ch_tt = str(ch.get("target_type") or "").lower()
            if ch_tt == "connection":
                ck = (str(ch.get("name") or ch.get("service_app") or "").strip().lower(), int(ch.get("port") or 0))
                if ck not in active_conn_keys:
                    bk.soft_delete_entity("connection", int(ch["id"]), db_path=self._db_path)
            elif ch_tt == "folder":
                fk = str(ch.get("uri_or_path") or "").strip().lower().rstrip("\\/")
                if fk and fk not in active_fld_keys:
                    bk.soft_delete_entity("folder", int(ch["id"]), db_path=self._db_path)
        self._refresh_context_strip()
        return True, f"Verified & Saved Workspace '{ws_data['name']}' to Hub DB"

    def _on_setup_persist_connection(self, conn_entry: dict) -> dict | None:
        """Immediately persist an added/auto-detected Workspace Connection into SQLite workspaces(target_type='connection')."""
        cname = str(conn_entry.get("name") or conn_entry.get("service_app") or "").strip()
        if not cname:
            return None
        pid = self._active_project_db_id()
        comps = [t for t in bk.list_targets_db(db_path=self._db_path) if str(t.get("target_type") or "") == "computer"]
        c0 = next((w for w in comps if pid is not None and w.get("project_id") == pid), None)
        if c0 is None:
            c0 = next((w for w in comps if w.get("is_default")), comps[0] if comps else None)
        if not c0 or not c0.get("id"):
            return None
        cport = int(conn_entry.get("port") or 0) or None
        proto = str(conn_entry.get("protocol") or "local").strip().lower() or "local"
        return bk.upsert_child_service_db(
            int(c0["id"]), cname, target_type="connection", service_app=cname,
            port=cport, protocol=proto, db_path=self._db_path,
        )

    def _pro_verify_project_cb(self, proj_data: dict) -> tuple[bool, str]:
        pdir = str(proj_data.get("folder") or "").strip()
        pname = str(proj_data.get("name") or "").strip()
        ptype = str(proj_data.get("project_type") or "IT Services").strip()
        extra_f = [str(f).strip() for f in (proj_data.get("extra_folders") or []) if str(f).strip()]
        proj.create_project(pdir, ptype, project_name=pname)
        brief = hpb.compile_structured_brief(
            entity_type="project", title=pname, project_type=ptype,
            workspace=proj_data.get("workspace") or {}, template=proj_data.get("template"),
            values=dict(proj_data.get("fields") or {}), folders=[pdir] + extra_f,
        )
        try:
            (Path(pdir) / "project_brief.md").write_text(brief["brief_markdown"], encoding="utf-8")
        except Exception:
            pass
        rec = bk.upsert_project_db(pdir, pname, ptype, db_path=self._db_path)
        self._active_project_id = int(rec["id"])
        subcats = [str(x).strip() for x in (proj_data.get("subcategories") or []) if str(x).strip()]
        scope_d = str(proj_data.get("scope_description") or "").strip()
        is_sa = bool(proj_data.get("is_standalone_app", False))
        pref_ide = str(proj_data.get("preferred_ide") or "").strip()
        bk.set_project_properties_db(
            pdir,
            subcategories=subcats,
            scope_description=scope_d,
            is_standalone_app=is_sa,
            preferred_ide=pref_ide,
            db_path=self._db_path,
        )
        try:
            import workspace as _hcb
            prof_p = _hcb.build_app_profile(
                pname, ptype, pdir,
                subcategories=subcats, scope_description=scope_d,
                is_standalone_app=is_sa, preferred_ide=pref_ide,
                include_remote_access=(ptype in ("IT Services", "WordPress & Websites")),
            )
            _hcb.save_app_profile(pdir, prof_p)
        except Exception:
            pass
        gh_url = str(proj_data.get("github_repo_url") or "").strip()
        gh_dir = str(proj_data.get("github_local_dir") or "").strip()
        if gh_url or gh_dir:
            try:
                bk.update_project_db(
                    int(rec["id"]),
                    {"github_repo_url": gh_url, "github_local_dir": gh_dir},
                    db_path=self._db_path,
                )
            except Exception:
                pass
        self._extra_folders = extra_f
        # Persist Project-attached folders directly into SQLite workspaces(target_type='folder', parent_workspace_id IS NULL)
        proj_id_int = int(rec["id"])
        active_pf_keys: set[str] = set()
        for ef in extra_f:
            active_pf_keys.add(ef.lower().rstrip("\\/"))
            with contextlib.suppress(Exception):
                bk.upsert_child_folder_db(None, ef, project_id=proj_id_int, db_path=self._db_path)
        for t_row in bk.list_targets_db(db_path=self._db_path):
            if str(t_row.get("target_type") or "").lower() != "folder" or t_row.get("parent_workspace_id") is not None:
                continue
            if t_row.get("project_id") != proj_id_int:
                continue
            t_meta_p: dict[str, Any] = {}
            with contextlib.suppress(Exception):
                pm = json.loads(str(t_row.get("metadata_json") or "{}"))
                if isinstance(pm, dict):
                    t_meta_p = pm
            if t_meta_p.get("task_id") is not None:
                continue
            fk = str(t_row.get("uri_or_path") or "").strip().lower().rstrip("\\/")
            if fk and fk not in active_pf_keys:
                with contextlib.suppress(Exception):
                    bk.soft_delete_entity("folder", int(t_row["id"]), db_path=self._db_path)
        self.platform_var.set(ptype)
        self.topic_dir_var.set(pdir)
        self._refresh_context_strip()
        return True, f"Verified & Saved Project '{pname}' ({ptype})"

    def _pro_verify_task_cb(self, task_data: dict) -> tuple[bool, str, dict]:
        title = str(task_data.get("title") or "").strip()
        item_type = str(task_data.get("item_type") or "Task").strip() or "Task"
        priority = str(task_data.get("priority") or "Medium").strip() or "Medium"
        status = str(task_data.get("status") or "Open").strip() or "Open"
        app_area = str(task_data.get("app_area") or "").strip()
        ui_elem = str(task_data.get("ui_element") or "").strip()
        desc = str(task_data.get("description") or "").strip()
        comments = str(task_data.get("comments") or "").strip()
        pdir = str(task_data.get("project_folder") or self.topic_dir_var.get() or "").strip()
        ptype = str(task_data.get("project_type") or self.platform_var.get() or "IT Services").strip()
        tflds = [str(f).strip() for f in (task_data.get("folders") or []) if str(f).strip()]
        existing_tdir = str(task_data.get("task_dir") or "").strip()
        tdir = Path(existing_tdir) if existing_tdir else (Path(pdir) / "Tasks" / re.sub(r'[<>:"/\\|?*]+', "_", title)[:80])
        tdir.mkdir(parents=True, exist_ok=True)
        brief = hpb.compile_structured_brief(
            entity_type="task", title=title, project_type=ptype,
            workspace=task_data.get("workspace") or {}, template=task_data.get("template"),
            values=dict(task_data.get("fields") or {}), folders=tflds,
        )
        sel_sk = [str(x).strip() for x in (task_data.get("selected_skills") or []) if str(x).strip()]
        sel_tl = [str(x).strip() for x in (task_data.get("selected_tools") or []) if str(x).strip()]
        brief.update({
            "item_type": item_type,
            "priority": priority,
            "status": status,
            "app_area": app_area,
            "ui_element": ui_elem,
            "description": desc,
            "comments": comments,
            "template_title": str(task_data.get("template_title") or ""),
            "parent_kind": str(task_data.get("parent_kind") or "project"),
            "parent_iid": str(task_data.get("parent_iid") or "project"),
            "fields": dict(task_data.get("fields") or {}),
            "selected_skills": sel_sk,
            "selected_tools": sel_tl,
            "folders": tflds,
        })
        if sel_sk or sel_tl:
            cap_lines = ["\n## Verified Skills & Tools"]
            if sel_sk:
                cap_lines.append(f"- **Skills:** {', '.join('/' + s for s in sel_sk)}")
            if sel_tl:
                cap_lines.append(f"- **Tools / MCPs:** {', '.join(sel_tl)}")
            brief["brief_markdown"] = str(brief.get("brief_markdown") or "").rstrip() + "\n" + "\n".join(cap_lines) + "\n"
        (tdir / "task.md").write_text(brief["brief_markdown"], encoding="utf-8")
        (tdir / "task.json").write_text(json.dumps(brief, indent=2, ensure_ascii=False), encoding="utf-8")
        if pdir and Path(pdir).is_dir() and sel_sk:
            try:
                bk.sync_workspace_skills(pdir, [{"name": s} for s in sel_sk], portable_root=IDE_ROOT)
            except Exception:
                pass
        enh_id = task_data.get("enh_id")
        if enh_id is not None and item_type in ("Error Report", "Enhancement Request"):
            e_st = "Closed" if status in ("Closed", "Completed") else ("In Progress" if status == "In Progress" else "Open")
            e_rec = bk.upsert_enhancement(
                title=title,
                request_type=item_type,
                description=desc,
                app_area=app_area or "Console Toolbar",
                ui_element=ui_elem or "General",
                priority=priority,
                status=e_st,
                project_id=self._active_project_db_id(),
                task_id=task_data.get("parent_task_id"),
                project_folder=pdir,
                notes=comments,
                item_id=int(enh_id),
                db_path=self._db_path,
            )
            meta = dict(e_rec or {})
            meta["enh_id"] = int(e_rec["id"]) if e_rec else int(enh_id)
            meta["task_dir"] = str(tdir)
            return True, f"Verified & Saved {item_type} '{title}'", meta
        t_rec = bk.upsert_task_db(
            pdir, str(tdir), title, ptype,
            description=desc,
            status=status,
            comments=comments,
            parent_task_id=task_data.get("parent_task_id"),
            item_type=item_type,
            priority=priority,
            schedule_type=str(task_data.get("schedule_type") or "one_off"),
            schedule_cadence=str(task_data.get("schedule_cadence") or ""),
            schedule_time=str(task_data.get("schedule_time") or ""),
            app_area=app_area,
            ui_element=ui_elem,
            db_path=self._db_path,
        )
        if isinstance(t_rec, dict) and t_rec.get("id") and (sel_sk or sel_tl):
            try:
                bk.update_task_db(
                    int(t_rec["id"]),
                    {"config_override_json": json.dumps({"selected_skills": sel_sk, "selected_tools": sel_tl}, ensure_ascii=False)},
                    db_path=self._db_path,
                )
            except Exception:
                pass
        if isinstance(t_rec, dict) and t_rec.get("id") and tflds:
            pid_for_tf = self._active_project_db_id()
            tid_for_tf = int(t_rec["id"])
            for tf in tflds:
                with contextlib.suppress(Exception):
                    bk.upsert_child_folder_db(
                        None, tf, project_id=pid_for_tf,
                        metadata={"task_id": tid_for_tf, "scope": "task"},
                        db_path=self._db_path,
                    )
        if hasattr(self, "console_task_var"):
            self.console_task_var.set(title)
        meta = dict(t_rec or {})
        meta["task_dir"] = str(tdir)
        if status == "Failed" and item_type != "Issue":
            try:
                iss = self._auto_record_issue(
                    "task_failed",
                    comments or desc or f"Task '{title}' marked as Failed.",
                    task_title=title,
                    task_id=(int(t_rec["id"]) if isinstance(t_rec, dict) and t_rec.get("id") else None),
                    task_dir=str(tdir),
                    project_dir=pdir,
                    extra={"item_type": item_type, "priority": priority},
                )
                if iss:
                    meta["auto_issue"] = iss
            except Exception:
                pass
        return True, f"Verified & Saved {item_type} '{title}'", meta

    def _send_work_item_to_cline(self, item_payload: dict) -> dict:
        """Export Task / Error / Enhancement to .md + .json, bind its per-Task Cline session, enable Plan mode, and start processing."""
        title = str(item_payload.get("title") or "Request").strip()
        item_type = str(item_payload.get("item_type") or "Task").strip() or "Task"
        pdir = str(item_payload.get("project_folder") or self.topic_dir_var.get() or str(IDE_ROOT)).strip()
        tdir_s = str(item_payload.get("task_dir") or "").strip()
        out_dir = Path(tdir_s) if tdir_s else (Path(pdir) / "Tasks" / re.sub(r'[<>:"/\\|?*]+', "_", title)[:80])
        res = bk.export_work_item_for_cline(out_dir, item_payload)
        # Snapshot any outgoing Task's session and bind/hydrate this Task's own Cline session
        task_rec = {
            "id": item_payload.get("db_id"),
            "task_dir": str(out_dir),
            "title": title,
            "item_type": item_type,
            "status": str(item_payload.get("status") or "Open"),
            "priority": str(item_payload.get("priority") or "Medium"),
        }
        prev_rec = getattr(self, "_active_task_record", None) or {}
        same_task = bool(prev_rec.get("task_dir")) and str(prev_rec.get("task_dir")).lower() == str(out_dir).lower()
        was_running = bool(hasattr(self, "cline_embed") and self.cline_embed is not None and self.cline_embed.is_running)
        if not same_task:
            self.activate_task_in_cline(task_rec, confirm_if_busy=False, launch_cline=False)
            was_running = False
        # 1. Force Plan mode (green slider + global-settings.json + Tab if Cline already running in Act mode)
        self._set_cline_mode("Plan", send_key=was_running)
        # 2. Switch view from Project Explorer to Embedded Cline Console
        self._sync_console_view_mode(launch_cline=True)
        # 3. Auto-paste & submit the request in Plan mode
        if hasattr(self, "cline_embed") and self.cline_embed is not None:
            self.cline_embed.send_prompt_text(
                res["prompt"],
                auto_submit=True,
                settle_ms=(450 if was_running else 2600),
            )
        msg = f"Sent {item_type} '{title}' to Cline in Plan mode -> {res['md_path']}"
        if hasattr(self, "help_var"):
            self.help_var.set(msg)
        if hasattr(self, "activity_var"):
            self.activity_var.set(msg)
        return res

    def _active_online_llm_slots(self) -> list[dict]:
        """Return strictly active (enabled + online + configured model) LLM slots in slot order."""
        out: list[dict] = []
        for s in sorted((self._llm_slots or []), key=lambda x: int(x.get("slot", 99))):
            snum = int(s.get("slot") or 0)
            if not snum or not bool(s.get("enabled", 1)):
                continue
            if not str(s.get("model") or "").strip():
                continue
            if self._llm_slot_health_mode(snum) != "online":
                continue
            out.append(s)
        return out

    def _has_any_online_llm(self) -> bool:
        """Return True whenever at least one enabled LLM server + model is currently online."""
        if self._active_online_llm_slots():
            return True
        gf = getattr(self, "_cline_gate_frame", None)
        if gf is not None and bool(getattr(gf, "verified", {}).get("llm")):
            return True
        return False

    def _open_cline_from_console_btn(self) -> None:
        gf = getattr(self, "_cline_gate_frame", None)
        if gf is not None:
            self._sync_console_view_mode(launch_cline=True)
            return
        self.show_console_setup_form()

    def _on_pro_setup_gate_change(self, ready: bool, missing: list[str]) -> None:
        self._sync_console_toolbar_visibility()
        if hasattr(self, "help_var"):
            if self._has_any_online_llm():
                self.help_var.set("Ready — an LLM is online. Click 'Open in Cline' anytime, or manage items in Project Explorer.")
            else:
                self.help_var.set("Connect or verify at least one online LLM to enable 'Open in Cline'.")

    def _load_setup_hidden_items(self) -> list[dict]:
        try:
            raw = bk.get_app_kv("project_setup_hidden_items", "[]", db_path=self._db_path)
            arr = json.loads(raw) if raw else []
            return arr if isinstance(arr, list) else []
        except Exception:
            return []

    def _save_setup_hidden_items(self, items: list[dict]) -> None:
        try:
            bk.set_app_kv("project_setup_hidden_items", json.dumps(items, ensure_ascii=False), db_path=self._db_path)
        except Exception:
            pass

    def _on_setup_soft_delete(self, kind: str, rec: dict) -> None:
        """Persist soft-delete (hide) of any Project Setup branch or leaf into SQLite so it remains recoverable."""
        gf = getattr(self, "_cline_gate_frame", None)
        if gf is not None:
            self._save_setup_hidden_items(list(getattr(gf, "_hidden_items", []) or []))
        try:
            if kind == "project":
                pid = self._active_project_db_id()
                if pid is not None:
                    rec["db_id"] = int(pid)
                    bk.soft_delete_entity("project", int(pid), db_path=self._db_path)
            elif kind == "workspace":
                host = str(rec.get("host") or "").strip().lower()
                label = str(rec.get("label") or "").strip().lower()
                for w in bk.list_targets_db(db_path=self._db_path):
                    if str(w.get("host") or "").strip().lower() == host or str(w.get("name") or "").strip().lower() == label:
                        rec["db_id"] = int(w["id"])
                        bk.soft_delete_entity("workspace", int(w["id"]), db_path=self._db_path)
                        break
            elif kind == "task":
                if rec.get("enh_id") is not None:
                    bk.soft_delete_entity("enhancement", int(rec["enh_id"]), db_path=self._db_path)
                else:
                    tid = rec.get("db_id") or self._active_task_db_id()
                    if tid is not None:
                        rec["db_id"] = int(tid)
                        bk.soft_delete_entity("task", int(tid), db_path=self._db_path)
            elif kind == "connection":
                conn_d = rec.get("connection") if isinstance(rec.get("connection"), dict) else {}
                cname = str(conn_d.get("name") or rec.get("label") or "").strip().lower()
                cport = int(conn_d.get("port") or 0)
                for w in bk.list_targets_db(db_path=self._db_path):
                    if str(w.get("target_type") or "") != "connection":
                        continue
                    wn = str(w.get("service_app") or w.get("name") or w.get("title") or "").strip().lower()
                    wp = int(w.get("port") or 0)
                    if wn == cname and (cport == 0 or wp == cport):
                        rec["db_id"] = int(w["id"])
                        bk.soft_delete_entity("connection", int(w["id"]), db_path=self._db_path)
                        break
            elif kind == "service":
                svc_d = rec.get("service") if isinstance(rec.get("service"), dict) else {}
                sname = str(svc_d.get("name") or rec.get("label") or "").strip().lower()
                sport = int(svc_d.get("port") or 0)
                for w in bk.list_targets_db(db_path=self._db_path):
                    if str(w.get("target_type") or "") not in ("service", "url"):
                        continue
                    wn = str(w.get("service_app") or w.get("name") or "").strip().lower()
                    wp = int(w.get("port") or 0)
                    if wn == sname and (sport == 0 or wp == sport):
                        rec["db_id"] = int(w["id"])
                        bk.soft_delete_entity("service", int(w["id"]), db_path=self._db_path)
                        break
            elif kind == "folder":
                fpath = str(rec.get("path") or rec.get("label") or "").strip()
                fnorm = fpath.lower().rstrip("\\/")
                if str(rec.get("parent") or "") == "project" and fnorm:
                    self._extra_folders = [f for f in (self._extra_folders or []) if str(f).strip().lower().rstrip("\\/") != fnorm]
                    self._sync_active_project_md()
                for w in bk.list_targets_db(db_path=self._db_path):
                    if str(w.get("target_type") or "") == "folder" and str(w.get("uri_or_path") or "").strip().lower().rstrip("\\/") == fnorm:
                        rec["db_id"] = int(w["id"])
                        bk.soft_delete_entity("folder", int(w["id"]), db_path=self._db_path)
                        break
            if gf is not None:
                self._save_setup_hidden_items(list(getattr(gf, "_hidden_items", []) or []))
        except Exception:
            pass
        if hasattr(self, "enhancements_tab"):
            self.enhancements_tab.refresh_parent_options()
        self._refresh_context_strip()
        if hasattr(self, "help_var"):
            self.help_var.set(f"Removed {kind.title()} '{rec.get('label', kind)}' — click 'Show Removed' to recover anytime.")

    def _on_setup_restore_deleted(self, kind: str, rec: dict) -> None:
        """Restore a previously hidden branch or leaf in SQLite and refresh parent lists."""
        gf = getattr(self, "_cline_gate_frame", None)
        if gf is not None:
            self._save_setup_hidden_items(list(getattr(gf, "_hidden_items", []) or []))
        try:
            if rec.get("enh_id") is not None:
                bk.restore_deleted_entity("enhancement", int(rec["enh_id"]), db_path=self._db_path)
            else:
                db_id = rec.get("db_id")
                if db_id is not None and kind in ("project", "workspace", "connection", "service", "folder", "task"):
                    bk.restore_deleted_entity(kind, int(db_id), db_path=self._db_path)
                if kind == "folder" and str(rec.get("parent") or "") == "project":
                    rpath = str(rec.get("path") or rec.get("label") or "").strip()
                    if rpath and rpath.lower().rstrip("\\/") not in {str(f).strip().lower().rstrip("\\/") for f in (self._extra_folders or [])}:
                        self._extra_folders.append(rpath)
                        self._sync_active_project_md()
        except Exception:
            pass
        if hasattr(self, "enhancements_tab"):
            self.enhancements_tab.refresh_parent_options()
        self._refresh_context_strip()
        if hasattr(self, "help_var"):
            self.help_var.set(f"Restored {kind.title()} '{rec.get('label', kind)}' cleanly.")

    def _on_setup_permanent_delete(self, kind: str, rec: dict) -> None:
        """Mark a previously removed branch or leaf status='Deleted' in SQLite (never shown in UI) and prune hidden metadata."""
        gf = getattr(self, "_cline_gate_frame", None)
        if gf is not None:
            self._save_setup_hidden_items(list(getattr(gf, "_hidden_items", []) or []))
        try:
            if rec.get("enh_id") is not None:
                bk.hard_delete_entity("enhancement", int(rec["enh_id"]), db_path=self._db_path)
            else:
                db_id = rec.get("db_id")
                if db_id is None and kind == "project":
                    db_id = self._active_project_db_id()
                elif db_id is None and kind == "task":
                    db_id = self._active_task_db_id()
                elif db_id is None and kind == "workspace":
                    host = str(rec.get("host") or "").strip().lower()
                    label = str(rec.get("label") or "").strip().lower()
                    for w in bk.list_targets_db(include_deleted=True, db_path=self._db_path):
                        if str(w.get("host") or "").strip().lower() == host or str(w.get("title") or w.get("name") or "").strip().lower() == label:
                            db_id = int(w["id"])
                            break
                elif db_id is None and kind == "folder":
                    fnorm = str(rec.get("path") or rec.get("label") or "").strip().lower().rstrip("\\/")
                    for w in bk.list_targets_db(include_deleted=True, db_path=self._db_path):
                        if str(w.get("target_type") or "") == "folder" and str(w.get("uri_or_path") or "").strip().lower().rstrip("\\/") == fnorm:
                            db_id = int(w["id"])
                            break
                elif db_id is None and kind == "connection":
                    conn_d = rec.get("connection") if isinstance(rec.get("connection"), dict) else {}
                    cname = str(conn_d.get("name") or rec.get("label") or "").strip().lower()
                    for w in bk.list_targets_db(include_deleted=True, db_path=self._db_path):
                        if str(w.get("target_type") or "") == "connection" and str(w.get("service_app") or w.get("title") or w.get("name") or "").strip().lower() == cname:
                            db_id = int(w["id"])
                            break
                elif db_id is None and kind == "service":
                    svc_d = rec.get("service") if isinstance(rec.get("service"), dict) else {}
                    sname = str(svc_d.get("name") or rec.get("label") or "").strip().lower()
                    for w in bk.list_targets_db(include_deleted=True, db_path=self._db_path):
                        if str(w.get("target_type") or "") in ("service", "url") and str(w.get("service_app") or w.get("title") or w.get("name") or "").strip().lower() == sname:
                            db_id = int(w["id"])
                            break
                if db_id is not None and kind in ("project", "workspace", "connection", "service", "folder", "task"):
                    bk.hard_delete_entity(kind, int(db_id), db_path=self._db_path)
        except Exception:
            pass
        self._refresh_context_strip()
        if hasattr(self, "help_var"):
            self.help_var.set(f"Marked {kind.title()} '{rec.get('label', kind)}' as Deleted.")

    def show_console_setup_form(self) -> setup_ui.SharedConsoleSetupForm:
        """Mount the two-pane Project Explorer form inside Console (with inline Errors & Enhancements below Details)."""
        if getattr(self, "_cline_gate_frame", None) is not None:
            try:
                self._cline_gate_frame.pack_forget()
                self._cline_gate_frame.destroy()
            except Exception:
                pass
        if hasattr(self, "split_ctrl_bar") and self.split_ctrl_bar.winfo_manager():
            self.split_ctrl_bar.pack_forget()
        if hasattr(self, "cline_footer_bar") and self.cline_footer_bar.winfo_manager():
            self.cline_footer_bar.pack_forget()
        if hasattr(self, "console_split") and self.console_split.winfo_manager():
            self.console_split.pack_forget()
        self._sync_split_overlays()
        self.chat_out.pack_forget()
        cur_pdir = self.topic_dir_var.get().strip() if hasattr(self, "topic_dir_var") else ""
        if cur_pdir and Path(cur_pdir).is_dir():
            try:
                bk.sync_project_details_from_profile(cur_pdir, db_path=self._db_path)
            except Exception:
                pass
        form = setup_ui.SharedConsoleSetupForm(
            self.resp_box,
            self,
            edition="core",
            app_root=IDE_ROOT,
            initial_state=self._build_pro_setup_initial_state(),
            fetch_models_fn=self._pro_fetch_models_adapter,
            pick_best_model_fn=pllm.pick_best_local_model,
            detect_os_fn=bk.detect_host_os_label,
            on_verify_llm=self._pro_verify_llm_cb,
            on_verify_workspace=self._pro_verify_workspace_cb,
            on_verify_project=self._pro_verify_project_cb,
            on_verify_task=self._pro_verify_task_cb,
            on_open_cline=lambda: self._sync_console_view_mode(launch_cline=True),
            on_gate_change=self._on_pro_setup_gate_change,
            external_launch_btn=getattr(self, "launch_cline_btn", None),
            is_llm_online_fn=self._has_any_online_llm,
            on_back=(lambda: self._sync_console_view_mode(launch_cline=True)) if self._has_any_online_llm() else None,
            on_open_admin_llm=None,
            on_open_admin_workspaces=None,
            on_open_projects_tab=None,
            on_soft_delete=self._on_setup_soft_delete,
            on_restore_deleted=self._on_setup_restore_deleted,
            on_permanent_delete=self._on_setup_permanent_delete,
            on_send_to_cline=self._send_work_item_to_cline,
            on_add_subproject=lambda: self._new_project_dialog(initial_parent_id=getattr(self, "_active_project_id", None)),
            on_open_subproject=lambda d: (self.open_project_dir(d, prompt_init=False), self.show_console_setup_form()),
            on_build_standalone_exe=self._build_standalone_exe_for_project,
            on_persist_connection=self._on_setup_persist_connection,
            hidden_items_init=self._load_setup_hidden_items(),
        )
        form.pack(fill="both", expand=True)
        self._cline_gate_frame = form
        self._sync_console_toolbar_visibility()
        return form

    def _is_cline_console_active(self) -> bool:
        return (
            getattr(self, "_cline_gate_frame", None) is None
            and self.agent_var.get() == "Cline"
            and (not self._console_show_transcript)
            and bool(self.cline_embed.winfo_manager())
        )

    def _sync_console_toolbar_visibility(self) -> None:
        """Synchronize uniform Console toolbar buttons for Project Setup vs. Cline Console."""
        cline_vis = self._is_cline_console_active()
        setup_vis = getattr(self, "_cline_gate_frame", None) is not None

        if hasattr(self, "open_close_project_btn"):
            if str(self.open_close_project_btn.cget("text")) != "Open Project":
                self.open_close_project_btn.configure(text="Open Project")
            self._set_btn_state(
                self.open_close_project_btn, "normal",
                tip="Select a folder: auto-loads an existing Project or opens the New Project & Workspace setup form.",
            )

        if hasattr(self, "launch_cline_btn"):
            if setup_vis:
                if str(self.launch_cline_btn.cget("text")) != "Open in Cline":
                    self.launch_cline_btn.configure(text="Open in Cline")
                self._set_btn_state(self.launch_cline_btn, "normal", tip="Return to Embedded Cline Console.")
            else:
                if str(self.launch_cline_btn.cget("text")) != "Project Explorer":
                    self.launch_cline_btn.configure(text="Project Explorer")
                self._set_btn_state(self.launch_cline_btn, "normal", tip="Open Project Explorer to inspect or configure Workspace, Project, Tasks, and Errors/Enhancements.")

        for wrap_attr, btn_attr in (
            ("_new_task_wrap", "console_new_task_btn"),
        ):
            wrap = getattr(self, wrap_attr, None)
            btn = getattr(self, btn_attr, None)
            if wrap is None or btn is None:
                continue
            if cline_vis:
                if not wrap.winfo_manager():
                    wrap.pack(side="left", anchor="center", padx=(4, 0))
            else:
                if wrap.winfo_manager():
                    wrap.pack_forget()

        vp_wrap = getattr(self, "_verify_plan_wrap", None)
        if vp_wrap is not None:
            cline_ui_vis = (
                (not setup_vis)
                and (not bool(getattr(self, "_simple_chat_active", False)))
                and self.agent_var.get() == "Cline"
                and (not self._console_show_transcript)
            )
            with contextlib.suppress(tk.TclError):
                if cline_ui_vis:
                    if not vp_wrap.winfo_manager():
                        after_w = getattr(self, "cline_mode_act_lbl", None)
                        if after_w is not None and after_w.winfo_manager():
                            vp_wrap.pack(side="left", anchor="center", padx=(10, 0), after=after_w)
                        else:
                            vp_wrap.pack(side="left", anchor="center", padx=(10, 0))
                elif vp_wrap.winfo_manager():
                    vp_wrap.pack_forget()

    def _sync_console_view_mode(self, launch_cline: bool = True) -> None:
        """Always display Embedded Cline panel by default (Project Setup is strictly on-demand via button)."""
        if not hasattr(self, "cline_embed") or not hasattr(self, "chat_out"):
            return
        if getattr(self, "_cline_gate_frame", None) is not None:
            try:
                self._cline_gate_frame.pack_forget()
                self._cline_gate_frame.destroy()
            except Exception:
                pass
            self._cline_gate_frame = None
        is_chat_ui = bool(getattr(self, "_simple_chat_active", False))
        use_embed = (self.agent_var.get() == "Cline") and (not self._console_show_transcript) and (not is_chat_ui)
        panes = self._pane_names() if hasattr(self, "console_paned") else []
        if is_chat_ui:
            if hasattr(self, "split_ctrl_bar") and self.split_ctrl_bar.winfo_manager():
                self.split_ctrl_bar.pack_forget()
            if hasattr(self, "cline_footer_bar") and self.cline_footer_bar.winfo_manager():
                self.cline_footer_bar.pack_forget()
            if hasattr(self, "console_split") and self.console_split.winfo_manager():
                self.console_split.pack_forget()
            if self.chat_out.winfo_manager():
                self.chat_out.pack_forget()
            if hasattr(self, "act_bar") and str(self.act_bar) in panes:
                self.console_paned.forget(self.act_bar)
            if hasattr(self, "inp_box") and str(self.inp_box) in panes:
                self.console_paned.forget(self.inp_box)
            if hasattr(self, "cline_embed") and self.cline_embed is not None:
                try:
                    self.cline_embed.set_visible(False)
                except Exception:
                    pass
            if hasattr(self, "workspace_embed") and self.workspace_embed is not None:
                try:
                    self.workspace_embed.set_visible(False)
                except Exception:
                    pass
            if hasattr(self, "chat_ui_panel") and not self.chat_ui_panel.winfo_manager():
                self.chat_ui_panel.pack(fill="both", expand=True)
        elif use_embed:
            if hasattr(self, "chat_ui_panel") and self.chat_ui_panel.winfo_manager():
                self.chat_ui_panel.pack_forget()
            if self.chat_out.winfo_manager():
                self.chat_out.pack_forget()
            if hasattr(self, "act_bar") and str(self.act_bar) in panes:
                self.console_paned.forget(self.act_bar)
            if hasattr(self, "inp_box") and str(self.inp_box) in panes:
                self.console_paned.forget(self.inp_box)
            if hasattr(self, "split_ctrl_bar") and not self.split_ctrl_bar.winfo_manager():
                self.split_ctrl_bar.pack(side="top", fill="x")
            if hasattr(self, "cline_footer_bar") and not self.cline_footer_bar.winfo_manager():
                self.cline_footer_bar.pack(side="bottom", fill="x")
            if hasattr(self, "console_split") and not self.console_split.winfo_manager():
                self.console_split.pack(fill="both", expand=True)
            if launch_cline and not self._start_hidden:
                _cdir = self.topic_dir_var.get().strip() or str(IDE_ROOT)
                self._preflight_trim_cline_session(_cdir, self._conv_id)
                self.cline_embed.start(_cdir, self._conv_id)
            if hasattr(self, "cline_embed") and self.cline_embed is not None:
                try:
                    self.cline_embed.set_visible(True)
                except Exception:
                    pass
            self._refresh_split_bar_state()
            self._sync_split_overlays()
        else:
            if hasattr(self, "chat_ui_panel") and self.chat_ui_panel.winfo_manager():
                self.chat_ui_panel.pack_forget()
            if hasattr(self, "split_ctrl_bar") and self.split_ctrl_bar.winfo_manager():
                self.split_ctrl_bar.pack_forget()
            if hasattr(self, "cline_footer_bar") and self.cline_footer_bar.winfo_manager():
                self.cline_footer_bar.pack_forget()
            if hasattr(self, "console_split") and self.console_split.winfo_manager():
                self.console_split.pack_forget()
            self._sync_split_overlays()
            self._apply_chat_ui_theme(False)
            if not self.chat_out.winfo_manager():
                self.chat_out.pack(fill="both", expand=True)
            if hasattr(self, "act_bar") and str(self.act_bar) not in panes:
                self.console_paned.add(self.act_bar, minsize=self._act_fixed_h, height=self._act_fixed_h, stretch="never")
            if hasattr(self, "inp_box") and str(self.inp_box) not in panes:
                self.console_paned.add(self.inp_box, minsize=self._px(82), height=self._px(92), stretch="always")
        self._sync_console_toolbar_visibility()

    def _toggle_console_top_panels(self) -> None:
        """Collapse or restore the Active Workspace panel cleanly using its corner up/down icon button."""
        panes = self._pane_names()
        if not self._top_panels_hidden:
            h1 = self.ctx_box.winfo_height()
            if h1 > 40:
                self._saved_top_heights = (0, h1)
            if hasattr(self, "ctx_body") and self.ctx_body.winfo_manager():
                self.ctx_body.pack_forget()
            if hasattr(self, "_ctx_restore_btn") and not self._ctx_restore_btn.winfo_manager():
                self._ctx_restore_btn.pack(side="right", padx=(4, 0))
            if str(self.ctx_box) in panes:
                self.console_paned.paneconfigure(self.ctx_box, height=self._px(28))
            self._top_panels_hidden = True
            self.toggle_panels_btn.configure(text="\u25bc")
            self._hover_tips[self.toggle_panels_btn] = "Expand the Active Workspace panel."
        else:
            if hasattr(self, "_ctx_restore_btn") and self._ctx_restore_btn.winfo_manager():
                self._ctx_restore_btn.pack_forget()
            if hasattr(self, "ctx_body") and not self.ctx_body.winfo_manager():
                self.ctx_body.pack(fill="both", expand=True)
            self._top_panels_hidden = False
            self.toggle_panels_btn.configure(text="\u25b2")
            self._hover_tips[self.toggle_panels_btn] = "Collapse the Active Workspace panel."
            self._autosize_ctx_box()
        self.save_cline_session_prefs()
        self.after_idle(self._sync_split_overlays)

    def _activity_sash_indices(self) -> tuple[int, int] | None:
        panes = self._pane_names()
        key = str(self.act_bar)
        if key not in panes:
            return None
        idx = panes.index(key)
        if idx < 1 or idx >= len(panes) - 1:
            return None
        return (idx - 1, idx)

    def move_activity_splitter(self, which: str, target_y: int) -> None:
        """Slide the fixed-height Activity bar via either its top or bottom splitter without resizing it."""
        pair = self._activity_sash_indices()
        if not pair:
            return
        s_above, s_below = pair
        sashw = int(self.console_paned.cget("sashwidth") or 6)
        h_act = self._act_fixed_h
        total_h = self.console_paned.winfo_height()
        if total_h <= 0:
            return
        resp_top = (self.console_paned.sash_coord(s_above - 1)[1] + sashw) if s_above > 0 else 0
        min_resp = self._px(80)
        min_inp = self._px(82)
        if which == "above":
            y_top = max(resp_top + min_resp, min(int(target_y), total_h - min_inp - h_act - sashw))
            y_bot = y_top + sashw + h_act
        else:
            y_bot = max(resp_top + min_resp + sashw + h_act, min(int(target_y), total_h - min_inp))
            y_top = y_bot - h_act - sashw
        self.console_paned.sash_place(s_above, 0, y_top)
        self.console_paned.sash_place(s_below, 0, y_bot)

    def _on_console_sash_press(self, event) -> None:
        ident = self.console_paned.identify(event.x, event.y)
        if ident and len(ident) >= 2 and ident[1] == "sash":
            self._drag_sash_idx = int(ident[0])
        else:
            self._drag_sash_idx = None

    def _on_console_sash_drag(self, event):
        if self._drag_sash_idx is None:
            return None
        panes = self._pane_names()
        if self._drag_sash_idx == 0 and panes and panes[0] == str(self.console_top_panel):
            self.move_top_panel_splitter(event.y)
            return "break"
        pair = self._activity_sash_indices()
        if not pair:
            return None
        s_above, s_below = pair
        if self._drag_sash_idx == s_above:
            self.move_activity_splitter("above", event.y)
            return "break"
        if self._drag_sash_idx == s_below:
            self.move_activity_splitter("below", event.y)
            return "break"
        return None

    def _on_console_sash_release(self, _event) -> None:
        self._drag_sash_idx = None








    # (Legacy Pro Projects tab removed; archived in Archive\Pro_Edition_Deprecated)














    def _refresh_console_project_task_selectors(self) -> None:
        """Populate shared Project & Task dropdowns (filtered by Platform, ordered logically) on both Console and Projects tabs."""
        if not hasattr(self, "project_cb") or not hasattr(self, "task_cb"):
            return
        projs: list[dict] = []
        if not self._start_hidden or self._db_path is not None:
            try:
                raw_pf = self.pm_flt_platform.get() if hasattr(self, "pm_flt_platform") else "All Project Types"
                pf_arg = "" if raw_pf in ("", "All", "All Platforms", "All Project Types") else raw_pf
                projs = bk.query_projects_db(platform=pf_arg, db_path=self._db_path)
            except Exception:
                projs = []
        projs.sort(key=lambda r: str(r.get("title") or "").lower())
        cur_pdir = self.topic_dir_var.get().strip()
        cur_pnorm = self._norm_path(cur_pdir)
        self._console_project_map.clear()
        p_labels: list[str] = []
        active_p_lbl = ""
        active_p_rec: dict | None = None
        for pr in projs:
            lbl = f"{pr.get('title') or Path(pr.get('folder_path', '')).name} [{pr.get('platform', '')}]"
            if lbl in self._console_project_map:
                lbl = f"{lbl} (#{pr['id']})"
            self._console_project_map[lbl] = pr
            p_labels.append(lbl)
            if cur_pnorm and self._norm_path(pr.get("folder_path", "")) == cur_pnorm:
                active_p_lbl = lbl
                active_p_rec = pr
        if not active_p_lbl and cur_pdir:
            fallback_lbl = f"{self._project_name or Path(cur_pdir).name} [{self.platform_var.get()}]"
            self._console_project_map[fallback_lbl] = {"folder_path": cur_pdir, "title": self._project_name, "platform": self.platform_var.get(), "tasks": []}
            p_labels.insert(0, fallback_lbl)
            active_p_lbl = fallback_lbl
        for cb_attr in ("project_cb", "pm_project_cb"):
            cb = getattr(self, cb_attr, None)
            if cb is not None:
                cb.configure(values=p_labels)
        if active_p_lbl:
            self.console_project_var.set(active_p_lbl)

        self._console_task_map.clear()
        t_labels = ["(No Active Task)"]
        active_t_lbl = "(No Active Task)"
        cur_tnorm = self._norm_path(self._task_dir)
        task_list = list(active_p_rec.get("tasks") or []) if active_p_rec else []
        if not task_list and cur_pdir and Path(cur_pdir).is_dir():
            for td_rec in bk.list_tasks(cur_pdir):
                task_list.append({"title": td_rec["name"], "task_dir": td_rec["task_dir"], "platform": td_rec.get("platform", ""), "status": td_rec.get("status", "Not Started")})
        _st_rank = {"In Progress": 0, "Started": 1, "Not On Schedule": 2, "On Schedule": 3, "Failed": 4, "Not Started": 5, "Scheduled": 6, "Completed": 7, "Cancelled": 8}
        task_list.sort(key=lambda tr: (_st_rank.get(str(tr.get("status") or ""), 5), str(tr.get("title") or tr.get("name") or "").lower()))
        for tr in task_list:
            tname = str(tr.get("title") or tr.get("name") or Path(tr.get("task_dir", "")).name)
            tlbl = tname if tname not in self._console_task_map else f"{tname} ({Path(tr.get('task_dir', '')).name})"
            self._console_task_map[tlbl] = tr
            t_labels.append(tlbl)
            if cur_tnorm and self._norm_path(tr.get("task_dir", "")) == cur_tnorm:
                active_t_lbl = tlbl
        for cb_attr in ("task_cb", "pm_task_cb"):
            cb = getattr(self, cb_attr, None)
            if cb is not None:
                cb.configure(values=t_labels)
        self.console_task_var.set(active_t_lbl)
        active_t_rec = self._console_task_map.get(active_t_lbl) if active_t_lbl != "(No Active Task)" else None
        self._sync_console_platform_display(active_p_rec=active_p_rec, active_t_rec=active_t_rec)

    def _sync_console_platform_display(
        self,
        active_p_rec: dict | None = None,
        active_t_rec: dict | None = None,
    ) -> str:
        """Compute read-only Platform text from active Task's Platform (if populated) else Project's Platform."""
        plat = ""
        if active_t_rec:
            tid = active_t_rec.get("id")
            if tid and (not self._start_hidden or self._db_path is not None):
                try:
                    t_db = bk.get_task_db(int(tid), db_path=self._db_path)
                    if t_db and str(t_db.get("platform") or "").strip():
                        plat = str(t_db["platform"]).strip()
                    else:
                        eff = bk.get_effective_task_config_db(int(tid), db_path=self._db_path)
                        if str(eff.get("platform") or "").strip():
                            plat = str(eff["platform"]).strip()
                except Exception:
                    pass
            if not plat and str(active_t_rec.get("platform") or "").strip():
                plat = str(active_t_rec["platform"]).strip()
        elif self._task_dir and Path(self._task_dir).is_dir():
            try:
                t_rec = bk.load_task(self._task_dir)
                if t_rec and str(t_rec.get("platform") or "").strip():
                    plat = str(t_rec["platform"]).strip()
            except Exception:
                pass
        if not plat and active_p_rec and str(active_p_rec.get("platform") or "").strip():
            plat = str(active_p_rec["platform"]).strip()
        if not plat:
            plat = self.platform_var.get().strip() or "IT Services"
        self.console_platform_var.set(plat)
        return plat








    def _load_llm_slots_ui(self) -> None:
        """Load the 3 LLM slots from SQLite into Console LLM state and dropdown."""
        if self._start_hidden and self._db_path is None:
            self._llm_slots = [dict(x) for x in bk.db.DEFAULT_LLM_SLOTS]
            self._saved_router_url = ""
        else:
            self._llm_slots = bk.load_llm_slots(db_path=self._db_path)
            val = bk.get_app_kv("external_router_url", "", db_path=self._db_path)
            self._saved_router_url = val.strip()
        self._refresh_llm_dropdown()
        try:
            self._known_llm_servers = bk.discover_active_llm_servers(
                portable_root=Path(self.port_dir_v.get().strip() or str(bk.IDE_ROOT)) if hasattr(self, "port_dir_v") else bk.IDE_ROOT,
                db_path=self._db_path,
                slots=self._llm_slots,
                probe_live=False,
            )
        except Exception:
            self._known_llm_servers = []
        if not self._start_hidden:
            self._probe_all_llm_slots(scan_lan=True)



    def _scan_llm_servers_now(self, silent: bool = False) -> None:
        """Run on-demand or startup localhost + LAN LLM server auto-discovery in the background."""
        if not silent:
            self.activity_var.set("Scanning localhost and local network (LAN) for active LLM servers...")
        slots = list(self._llm_slots)
        port_root = Path(self.port_dir_v.get().strip() or str(bk.IDE_ROOT)) if hasattr(self, "port_dir_v") else bk.IDE_ROOT
        db_p = self._db_path
        vp = self._vault_path

        def worker():
            try:
                found = bk.discover_active_llm_servers(
                    portable_root=port_root, db_path=db_p, slots=slots,
                    probe_live=True, vault_path=vp, include_cloud_catalog=True, scan_network=True,
                )
            except Exception:
                found = []
            self._q.put(("llm_known_servers" if silent else "llm_known_servers_scan", found))

        threading.Thread(target=worker, daemon=True).start()



    def _slot_is_enabled(self, slot_num: int) -> bool:
        s = next((x for x in (self._llm_slots or []) if int(x.get("slot") or 0) == int(slot_num)), None)
        return bool(s.get("enabled", 1)) if s is not None else False

    def _count_other_enabled_llms(self, exclude_slot: int) -> int:
        """Count how many LLM slots other than exclude_slot are currently enabled."""
        return sum(
            1 for s in (self._llm_slots or [])
            if int(s["slot"]) != int(exclude_slot) and bool(s.get("enabled", 1))
        )

    def _llm_slot_health_mode(self, slot_num: int) -> str:
        """Return exact LLM health mode: 'checking', 'loading', 'server_offline' (Red), 'model_unavailable' (Amber), or 'online'."""
        snum = int(slot_num)
        if snum in self._llm_slot_states and self._llm_slot_states[snum][0] == "green":
            return "online"
        if self._is_local_llm_slot(snum) and getattr(self, "_local_llm_toggle_busy", "") in ("starting", "verifying"):
            return "loading"
        if snum not in self._llm_slot_states:
            if getattr(self, "_start_hidden", False):
                return "online"
            if not self._slot_is_enabled(snum):
                return "online"
            return "checking"
        col, msg = self._llm_slot_states.get(snum, ("gray", "Checking, please wait..."))
        low = (msg or "").lower()
        if col == "green":
            return "online"
        if col == "gray":
            if "disabled" in low:
                return "online"
            if "checking" in low:
                return "online" if getattr(self, "_start_hidden", False) else "checking"
            return "server_offline"
        if col == "amber":
            if "web search" in low:
                return "online"
            if any(k in low for k in ("loading", "warming", "starting")):
                return "loading"
            return "model_unavailable"
        if col == "red":
            if any(k in low for k in ("model", "not loaded", "not configured", "api key")) and not any(
                k in low for k in ("offline", "off-line", "unreachable", "no internet", "base url blank")
            ):
                return "model_unavailable"
            return "server_offline"
        return "server_offline"

    def _is_local_llm_slot(self, slot_num: int) -> bool:
        """Return True strictly when slot_num points to the managed LocalLLM (llama-server) instance."""
        s = next((x for x in (self._llm_slots or []) if int(x.get("slot") or 0) == int(slot_num)), None)
        if not s:
            return False
        root = Path((self.port_dir_v.get().strip() if hasattr(self, "port_dir_v") else "") or str(IDE_ROOT))
        return bool(pllm.is_portable_llm_slot(s, root))

    def _is_llm_slot_offline(self, slot_num: int) -> bool:
        """Return True when the LLM slot's server or model is currently offline/unavailable."""
        return self._llm_slot_health_mode(slot_num) != "online"

    def _style_llm_toggle_widget(
        self, btn, slot_num: int, on: bool, offline: bool = False, health_mode: str | None = None,
    ) -> None:
        mode = health_mode or self._llm_slot_health_mode(slot_num)
        if offline and mode == "online":
            mode = "server_offline"
        if isinstance(btn, ToggleSwitch):
            is_con_local = (
                btn is getattr(self, "_console_llm_toggle_switches", {}).get(int(slot_num))
                and self._is_local_llm_slot(slot_num)
            )
            busy_state = getattr(self, "_local_llm_toggle_busy", "") if is_con_local else ""
            if busy_state in ("starting", "verifying", "stopping"):
                lbl_txt = "Stopping..." if busy_state == "stopping" else "Starting..."
                btn.set_status(
                    False, state="disabled", text=lbl_txt,
                    fg=BRAG_STATUS_FG["amber"], offline=True, offline_color="#d97706",
                )
                tip = f"LocalLLM server is {lbl_txt.lower()}"
            elif mode == "checking":
                btn.set_status(
                    False, state="disabled", text="Checking...",
                    fg="#64748b", offline=True, offline_color="#64748b",
                )
                srv_nm_c = self._slot_display_server_name(int(slot_num), fallback=f"LLM {slot_num}")
                tip = f"Checking {srv_nm_c}, please wait..."
            elif mode == "loading":
                _c, detail = self._llm_slot_states.get(int(slot_num), ("amber", "Loading model..."))
                btn.set_status(
                    False, state="disabled", text="Loading...",
                    fg=BRAG_STATUS_FG["amber"], offline=True, offline_color="#d97706",
                )
                srv_nm_l = self._slot_display_server_name(int(slot_num), fallback=f"LLM {slot_num}")
                tip = f"{srv_nm_l} is online and loading model ({detail})."
            elif mode == "server_offline":
                _c, detail = self._llm_slot_states.get(int(slot_num), ("red", "Server unreachable"))
                btn.set_status(
                    False, state=("normal" if is_con_local else "disabled"), text="Offline",
                    fg=BRAG_STATUS_FG["red"], offline=True, offline_color="#c62828",
                )
                tip = (
                    f"LocalLLM server is OFFLINE ({detail}). Click to START LocalLLM server."
                    if is_con_local
                    else f"LLM {slot_num} server is OFFLINE ({detail})."
                )
            elif mode == "model_unavailable":
                _c, detail = self._llm_slot_states.get(int(slot_num), ("amber", "Model unavailable"))
                btn.set_status(
                    False, state=("normal" if is_con_local else "disabled"), text="Offline",
                    fg=BRAG_STATUS_FG["amber"], offline=True, offline_color="#d97706",
                )
                tip = (
                    f"LocalLLM model unavailable ({detail}). Click to START / reload LocalLLM server."
                    if is_con_local
                    else f"LLM {slot_num} server is online, but the model is unavailable ({detail})."
                )
            elif on:
                btn.set_status(True, state="normal", text="Active", fg=BRAG_STATUS_FG["green"], offline=False)
                tip = (
                    "LocalLLM server is ACTIVE (Green). Click to STOP LocalLLM server."
                    if is_con_local
                    else f"LLM {slot_num} is ACTIVE (Green). Toggle switch to turn off."
                )
            else:
                btn.set_status(False, state="normal", text="Off", fg="#555555", offline=False)
                tip = (
                    "LocalLLM server is OFF. Click to START / activate LocalLLM server."
                    if is_con_local
                    else f"LLM {slot_num} is OFF. Toggle switch to activate."
                )
            self._hover_tips[btn] = tip
            if btn.caption_lbl is not None:
                self._hover_tips[btn.caption_lbl] = tip
            return
        if mode == "checking":
            btn.configure(
                text="Checking...", bg=BTN_DIS_BG, fg="#64748b", disabledforeground="#64748b",
                activebackground=BTN_DIS_BG, activeforeground="#64748b",
                relief="flat", state="disabled", cursor="arrow",
            )
            self._hover_tips[btn] = f"Checking LLM {slot_num}, please wait..."
        elif mode == "server_offline":
            _c, detail = self._llm_slot_states.get(int(slot_num), ("red", "Server unreachable"))
            btn.configure(
                text="Offline", bg=BTN_DIS_BG, fg=BRAG_STATUS_FG["red"], disabledforeground=BRAG_STATUS_FG["red"],
                activebackground=BTN_DIS_BG, activeforeground=BRAG_STATUS_FG["red"],
                relief="flat", state="disabled", cursor="arrow",
            )
            self._hover_tips[btn] = f"LLM {slot_num} server is OFFLINE ({detail})."
        elif mode == "model_unavailable":
            _c, detail = self._llm_slot_states.get(int(slot_num), ("amber", "Model unavailable"))
            btn.configure(
                text="Offline", bg=BTN_DIS_BG, fg=BRAG_STATUS_FG["amber"], disabledforeground=BRAG_STATUS_FG["amber"],
                activebackground=BTN_DIS_BG, activeforeground=BRAG_STATUS_FG["amber"],
                relief="flat", state="disabled", cursor="arrow",
            )
            self._hover_tips[btn] = f"LLM {slot_num} server is online, but the model is unavailable ({detail})."
        elif on:
            btn.configure(
                text="Enabled", bg=BTN_EN_BG, fg=BRAG_STATUS_FG["green"], disabledforeground=BRAG_STATUS_FG["green"],
                activebackground=BTN_EN_ACT, activeforeground=BRAG_STATUS_FG["green"],
                relief="raised", state="normal", cursor="hand2",
            )
            self._hover_tips[btn] = f"LLM {slot_num} is ENABLED (Green). Click to disable."
        else:
            btn.configure(
                text="Disabled", bg=BTN_EN_BG, fg="#000000", disabledforeground=BTN_DIS_FG,
                activebackground=BTN_EN_ACT, activeforeground="#000000",
                relief="sunken", state="normal", cursor="hand2",
            )
            self._hover_tips[btn] = f"LLM {slot_num} is DISABLED. Click to enable."

    def _style_llm_toggle(self, slot_num: int) -> None:
        snum = int(slot_num)
        on = self._slot_is_enabled(snum)
        mode = self._llm_slot_health_mode(snum)
        is_off = (mode != "online")
        con_sw = getattr(self, "_console_llm_toggle_switches", {}).get(snum)
        if con_sw is not None:
            try:
                self._style_llm_toggle_widget(con_sw, snum, on, offline=is_off, health_mode=mode)
            except tk.TclError:
                pass
        cbtn = self._console_llm_toggle_btns.get(snum)
        if cbtn is not None and cbtn is not con_sw:
            try:
                self._style_llm_toggle_widget(cbtn, snum, on, offline=is_off, health_mode=mode)
            except tk.TclError:
                pass

    def _toggle_console_local_llm_server(
        self,
        slot_num: int,
        *,
        starter=None,
        stopper=None,
        running_checker=None,
        wait_ready_sec: float = 240.0,
        synchronous: bool = False,
    ) -> bool:
        """Start or stop the managed LocalLLM server directly from its Console Offline/Active toggle switch."""
        if getattr(self, "_local_llm_toggle_busy", ""):
            return False
        snum = int(slot_num)
        is_online = (self._llm_slot_health_mode(snum) == "online")
        is_active = is_online and self._slot_is_enabled(snum)
        want_start = not is_active
        root = Path((self.port_dir_v.get().strip() if hasattr(self, "port_dir_v") else "") or str(IDE_ROOT))
        slot_rec = next((x for x in (self._llm_slots or []) if int(x.get("slot") or 0) == snum), {}) or {}
        model_fname, slot_port = pllm.resolve_slot_local_llm_target(slot_rec, root)

        self._llm_probe_gen += 1
        self._local_llm_toggle_busy = "starting" if want_start else "stopping"
        if want_start:
            self._llm_slot_states[snum] = ("amber", "Starting LocalLLM...")
            self._update_thinking_progress({"phase": "local_llm_starting", "message": "LocalLLM Starting..."})
            self._refresh_context_strip()
        else:
            self._sync_composer_llm_readiness()
        self._style_llm_toggle(snum)
        self._sync_llm_chat_link(snum, slot_rec)
        self._log_llm_statuses("local_llm_toggle_start" if want_start else "local_llm_toggle_stop")
        port_lbl = f" on :{slot_port}" if slot_port else ""
        act_msg = f"Starting LocalLLM server{port_lbl} (loading model)..." if want_start else f"Stopping LocalLLM server{port_lbl}..."
        self.activity_var.set(act_msg)
        self.help_var.set(act_msg)

        def _worker():
            chk_ready = running_checker or (lambda r: pllm.is_portable_llm_ready(r, port=slot_port))
            chk_tcp = running_checker or (lambda r: pllm.is_portable_llm_running(r, port=slot_port))
            try:
                if want_start:
                    if not chk_ready(root):
                        if starter is not None:
                            msg = str(starter(root) or "LocalLLM server started.")
                        else:
                            if not pllm.llama_server_exe(root).is_file():
                                raise RuntimeError("LocalLLM binary is not installed under LocalLLM\\llama\\.")
                            msg = pllm.start_portable_llm(
                                root,
                                model_filename=model_fname,
                                port=slot_port,
                                on_spawned=lambda: setattr(self, "_started_portable_llm", True),
                            )
                        self._started_portable_llm = True
                        deadline = time.time() + max(1.0, float(wait_ready_sec))
                        while time.time() < deadline:
                            if self._closing:
                                return
                            if chk_ready(root):
                                break
                            if starter is None and not pllm.is_portable_llm_process_alive(root) and not chk_tcp(root):
                                tail = ""
                                try:
                                    lp = pllm.server_log_path(root)
                                    if lp.is_file():
                                        tail = lp.read_text(encoding="utf-8", errors="ignore")[-240:].strip()
                                except Exception:
                                    pass
                                raise RuntimeError(f"LocalLLM exited while loading model. {tail}")
                            time.sleep(0.4)
                        if not chk_ready(root):
                            raise RuntimeError(f"LocalLLM did not become ready within {int(wait_ready_sec)}s (still loading or blocked).")
                    else:
                        msg = "LocalLLM server is already running."
                    self._q.put(("local_llm_toggle_done", (snum, "started", True, msg)))
                else:
                    if stopper is not None:
                        stopper(root)
                    else:
                        pllm.stop_portable_llm(root, port=slot_port)
                    deadline = time.time() + 6.0
                    while time.time() < deadline and chk_tcp(root):
                        time.sleep(0.25)
                    self._q.put(("local_llm_toggle_done", (snum, "stopped", True, "LocalLLM server stopped.")))
            except Exception as ex:
                self._q.put(("local_llm_toggle_done", (snum, ("started" if want_start else "stopped"), False, str(ex))))

        if synchronous:
            _worker()
            self._poll_queue()
        else:
            threading.Thread(target=_worker, daemon=True).start()
        return True

    def _toggle_llm_slot(self, slot_num: int, from_console: bool = False) -> bool:
        """Toggle an LLM slot Enabled/Disabled (or start/stop LocalLLM server directly from Console)."""
        if from_console and self._is_local_llm_slot(slot_num):
            return self._toggle_console_local_llm_server(slot_num)
        snum = int(slot_num)
        cur_on = self._slot_is_enabled(snum)
        want_enabled = not cur_on
        if self._is_llm_slot_offline(snum):
            self._style_llm_toggle(snum)
            if snum in self._llm_menu_en_vars:
                self._llm_menu_en_vars[snum].set(cur_on)
            msg = f"LLM {snum} is Off-Line and cannot be enabled."
            self.activity_var.set(msg)
            return False
        if (not want_enabled) and self._count_other_enabled_llms(snum) == 0:
            self._style_llm_toggle(snum)
            if snum in self._llm_menu_en_vars:
                self._llm_menu_en_vars[snum].set(True)
            msg = "At least one LLM model must remain enabled."
            self.activity_var.set(msg)
            if not self._start_hidden:
                messagebox.showinfo("LLM Required", msg, parent=self)
            return False
        if snum in self._llm_menu_en_vars:
            self._llm_menu_en_vars[snum].set(want_enabled)
        self._persist_llm_slot_enabled(snum, want_enabled)
        return True

    def _persist_llm_slot_enabled(
        self,
        slot_num: int,
        enabled: bool,
        *,
        preserve_state: tuple[str, str] | None = None,
        trigger_probe: bool = True,
    ) -> None:
        """Persist an Enabled/Disabled change cleanly and synchronize Console immediately."""
        snum = int(slot_num)
        cur = next((s for s in self._llm_slots if int(s["slot"]) == snum), None)
        if cur is None:
            return
        saved = bk.save_llm_slot(
            snum,
            str(cur.get("name") or f"LLM {snum}"),
            str(cur.get("tier") or "Local"),
            str(cur.get("provider") or "openai"),
            str(cur.get("base_url") or ""),
            str(cur.get("model") or ""),
            int(cur.get("context_window") or 32768),
            int(cur.get("max_tokens") or 16384),
            bool(enabled),
            db_path=self._db_path,
        )
        self._llm_slots = [saved if int(x["slot"]) == snum else x for x in self._llm_slots]
        self._llm_probe_gen += 1
        if preserve_state is not None:
            self._llm_slot_states[snum] = preserve_state
        elif not enabled:
            self._llm_slot_states[snum] = ("gray", "Disabled")
            if self._llm_in_use_slot == snum:
                self._llm_in_use_slot = None
        else:
            self._llm_slot_states[snum] = ("gray", "Checking, please wait...")
        self._style_llm_toggle(snum)
        self._refresh_llm_dropdown()
        self._refresh_context_strip()
        self._sync_llm_ready_from_slot_states()
        self._update_send_state(set_activity=False)
        self.activity_var.set(f"LLM {snum} ({saved.get('name', '')}) {'enabled' if enabled else 'disabled'}.")
        if trigger_probe and (not self._start_hidden):
            self._probe_all_llm_slots(force=True)

    def get_selected_llm_slots(self) -> list[int]:
        """Return active slot numbers if Auto Select is ON, else strictly the user's checked slot(s) (never auto-switches)."""
        if self._llm_auto_var.get():
            return [int(s["slot"]) for s in self._active_online_llm_slots()]
        return [
            int(s["slot"])
            for s in sorted((self._llm_slots or []), key=lambda x: int(x.get("slot", 99)))
            if int(s.get("slot") or 0) in self._llm_sel_vars and bool(self._llm_sel_vars[int(s["slot"])].get())
        ]

    def set_selected_llm_slots(self, slot_nums: list[int] | None) -> None:
        """Programmatically select Auto Select (None/empty) or one/more configured LLM slot numbers."""
        if not slot_nums:
            self._llm_auto_var.set(True)
            for v in self._llm_sel_vars.values():
                v.set(False)
        else:
            wanted = {int(n) for n in slot_nums}
            self._llm_auto_var.set(False)
            for n in wanted:
                if n not in self._llm_sel_vars:
                    self._llm_sel_vars[n] = tk.BooleanVar(value=True)
            for n, v in self._llm_sel_vars.items():
                v.set(n in wanted)
        self._on_llm_choice_change(from_auto=not bool(slot_nums))

    def _update_llm_choice_caption(self) -> None:
        active = self._active_online_llm_slots()
        if self._llm_auto_var.get():
            if not active:
                self.llm_choice_var.set("No Active LLMs")
                if hasattr(self, "llm_cb"):
                    self._bind_hover(
                        self.llm_cb,
                        f"No active (online) LLM servers/models are available. {self._offline_llm_action_hint().capitalize()} or enable/configure an online LLM server in Active Project.",
                    )
                return
            if hasattr(self, "llm_cb"):
                self._bind_hover(self.llm_cb, "Select 'Auto Select' or pick specific active (online) AI models.")
            self.llm_choice_var.set("Auto Select")
            return
        # Auto Select is OFF: NEVER silently revert to Auto Select when the chosen LLM goes offline/loading/disabled.
        active_ids = {int(s["slot"]) for s in active}
        picked_all = [
            s for s in sorted((self._llm_slots or []), key=lambda x: int(x.get("slot", 99)))
            if int(s.get("slot") or 0) in self._llm_sel_vars and bool(self._llm_sel_vars[int(s["slot"])].get())
        ]
        if not picked_all:
            self.llm_choice_var.set("No LLM Selected" if active else "No Active LLMs")
            if hasattr(self, "llm_cb"):
                self._bind_hover(self.llm_cb, "Auto Select is OFF and no LLM is selected. Pick an LLM or enable Auto Select.")
            return
        if hasattr(self, "llm_cb"):
            self._bind_hover(self.llm_cb, "Auto Select is OFF — pinned strictly to your selected LLM(s). No automatic switching.")
        if len(picked_all) == 1:
            s = picked_all[0]
            snum = int(s["slot"])
            mdl = (s.get("model") or "").strip() or "(no model)"
            st_tag = ""
            if snum not in active_ids:
                hm = self._llm_slot_health_mode(snum)
                if not s.get("enabled", 1):
                    st_tag = " [Disabled]"
                elif hm in ("loading", "checking", "warning"):
                    st_tag = " [Loading]"
                else:
                    st_tag = " [Offline]"
            self.llm_choice_var.set(f"LLM {snum} [{s.get('tier', 'Local')}]: {s.get('name', '')} ({mdl}){st_tag}")
        else:
            names = " + ".join(f"LLM {s['slot']} [{s.get('tier', 'Local')}]" for s in picked_all)
            self.llm_choice_var.set(f"Multi ({len(picked_all)}): {names}")

    def _refresh_llm_dropdown(self) -> None:
        self.llm_menu.delete(0, "end")
        active_slots = self._active_online_llm_slots()
        self._llm_choice_map = {"Auto Select": None} if active_slots else {}
        self.llm_menu.add_checkbutton(
            label="Auto Select (All Active LLMs)" if active_slots else "Auto Select (No Active LLMs)",
            variable=self._llm_auto_var,
            state="normal" if active_slots else "disabled",
            command=lambda: self._on_llm_choice_change(from_auto=True),
        )
        self.llm_menu.add_separator()
        configured_nums = {int(s["slot"]) for s in (self._llm_slots or [])}
        for old_k in list(self._llm_sel_vars):
            if old_k not in configured_nums:
                self._llm_sel_vars.pop(old_k, None)
        if not active_slots:
            self.llm_menu.add_command(label="(No Active / Online LLM Servers)", state="disabled")
        else:
            for s in active_slots:
                snum = int(s["slot"])
                if snum not in self._llm_sel_vars:
                    self._llm_sel_vars[snum] = tk.BooleanVar(value=False)
                mdl = (s.get("model") or "").strip() or "(no model)"
                lbl = f"LLM {snum} [{s.get('tier', 'Local')}]: {s.get('name', '')} ({mdl})"
                self._llm_choice_map[lbl] = snum
                self.llm_menu.add_checkbutton(
                    label=lbl,
                    variable=self._llm_sel_vars[snum],
                    command=lambda n=snum: self._on_llm_choice_change(from_auto=False, toggled_slot=n),
                )
        self.llm_menu.add_separator()
        en_sub = tk.Menu(self.llm_menu, tearoff=0)
        for s in sorted(self._llm_slots, key=lambda x: int(x["slot"])):
            snum = int(s["slot"])
            is_on = bool(s.get("enabled", 1))
            is_off = self._is_llm_slot_offline(snum)
            is_local = self._is_local_llm_slot(snum)
            var = self._llm_menu_en_vars.get(snum)
            if var is None:
                var = tk.BooleanVar(value=is_on and (not is_off))
                self._llm_menu_en_vars[snum] = var
            else:
                var.set(is_on and (not is_off))
            suffix = " [Off-Line — Click to Start]" if (is_off and is_local) else (" [Off-Line]" if is_off else "")
            en_sub.add_checkbutton(
                label=f"LLM {snum} [{s.get('tier', 'Local')}]: {s.get('name', '')}{suffix}",
                variable=var,
                state="normal" if (is_local or not is_off) else "disabled",
                command=lambda n=snum: self._toggle_llm_slot(n, from_console=True),
            )
        existing_snums = {int(s["slot"]) for s in self._llm_slots}
        next_free = next((n for n in (1, 2, 3) if n not in existing_snums), None)
        if next_free is not None:
            en_sub.add_separator()
            en_sub.add_command(
                label=f"+ Add LLM {next_free}...",
                command=lambda n=next_free: self._change_console_llm_slot(n),
            )
        self.llm_menu.add_cascade(label="Enable / Disable Models", menu=en_sub)
        self._update_llm_choice_caption()
        self._sync_verify_plan_btn()

    def _on_llm_choice_change(self, from_auto: bool = False, toggled_slot: int | None = None) -> None:
        if from_auto:
            if self._llm_auto_var.get():
                for v in self._llm_sel_vars.values():
                    v.set(False)
            elif not any(v.get() for v in self._llm_sel_vars.values()):
                self._llm_auto_var.set(True)
        else:
            any_checked = any(v.get() for v in self._llm_sel_vars.values())
            self._llm_auto_var.set(not any_checked)
        self._update_llm_choice_caption()
        picked = self.get_selected_llm_slots()
        if (not self._llm_auto_var.get()) and len(picked) == 1:
            slot = next((s for s in self._llm_slots if int(s["slot"]) == picked[0]), None)
            self._llm_in_use_slot = int(picked[0])
            if slot and (slot.get("model") or "").strip() and not self._start_hidden:
                try:
                    info = bk.activate_llm_slot(slot)
                    self._llm_switched = bool(self._conv_id or self._chat_turns)
                    self._refresh_llm_bar()
                    self.activity_var.set("LLM selection updated.")
                except Exception as ex:
                    self.activity_var.set(f"LLM switch warning: {ex}")
        elif not (self._chat_proc and self._chat_proc.poll() is None):
            self._llm_in_use_slot = None
        if self._task_dir:
            self.mark_task_dirty()
        if not self._start_hidden:
            self._sync_embedded_cline_llm(restart_if_running=True)
        self.save_cline_session_prefs()
        self._refresh_context_strip()


    def _get_listed_llm_slots(self) -> list[dict]:
        """Return up to MAX_LISTED_LLMS (3) visible LLM slots in slot order."""
        return [
            s for s in sorted(self._llm_slots or [], key=lambda x: int(x.get("slot") or 99))
            if int(s.get("slot") or 0) not in self._console_hidden_llm_slots
        ][:self.MAX_LISTED_LLMS]

    def _next_available_llm_slot(self) -> int | None:
        """Return the lowest available slot number in 1..MAX_LISTED_LLMS not currently listed, or None if full."""
        listed = self._get_listed_llm_slots()
        if len(listed) >= self.MAX_LISTED_LLMS:
            return None
        used = {int(s["slot"]) for s in listed}
        for cand in range(1, self.MAX_LISTED_LLMS + 1):
            if cand not in used:
                return cand
        return None

    def _sync_add_llm_button(self) -> None:
        """Enable '+ Add LLM' when fewer than 3 LLMs are listed and disable at the maximum of 3."""
        btn = getattr(self, "_add_llm_btn", None)
        if btn is None:
            return
        try:
            if not btn.winfo_exists():
                return
            if not btn.winfo_manager():
                btn.pack(side="right", padx=(0, 6))
            can_add = self._next_available_llm_slot() is not None
            if can_add:
                btn.configure(
                    state="normal", bg=BTN_EN_BG, fg=BTN_EN_FG,
                    activebackground=BTN_EN_ACT, activeforeground=BTN_EN_FG,
                    relief="raised", cursor="hand2",
                )
                self._hover_tips[btn] = f"Add a new LLM Server / Model (maximum {self.MAX_LISTED_LLMS} listed at one time)."
            else:
                btn.configure(
                    state="disabled", bg=BTN_DIS_BG, fg=BTN_DIS_FG,
                    activebackground=BTN_DIS_BG, activeforeground=BTN_DIS_FG,
                    relief="flat", cursor="arrow",
                )
                self._hover_tips[btn] = (
                    f"Maximum of {self.MAX_LISTED_LLMS} LLM Servers / Models are already listed. Remove one to add another."
                )
        except tk.TclError:
            pass

    def _add_console_llm_slot(self) -> bool:
        """Open the inline LLM Setup form to add a new LLM Server / Model (maximum 3 listed at one time)."""
        next_slot = self._next_available_llm_slot()
        if next_slot is None:
            msg = f"Maximum of {self.MAX_LISTED_LLMS} LLM Servers / Models can be listed at one time. Remove one first."
            if hasattr(self, "activity_var"):
                self.activity_var.set(msg)
            self._sync_add_llm_button()
            return False
        self._change_console_llm_slot(next_slot, is_new=True)
        return True

    def _remove_console_llm_slot(self, slot_num: int) -> bool:
        """Remove an LLM slot from Console Active Workspace & SQLite (when >1 LLM is listed; protects sole online LLM)."""
        snum = int(slot_num)
        listed = [int(x["slot"]) for x in self._get_listed_llm_slots()]
        if len(listed) <= 1 or snum not in listed:
            self.activity_var.set("At least one LLM Server/Model must remain listed.")
            return False
        online = [
            int(x["slot"]) for x in self._get_listed_llm_slots()
            if bool(x.get("enabled", 1))
            and not self._is_llm_slot_offline(int(x["slot"]))
            and self._llm_slot_states.get(int(x["slot"]), ("gray", ""))[0] in ("green", "amber")
        ]
        if online == [snum]:
            self.activity_var.set("At least one online LLM Server/Model must remain active.")
            return False
        slot = next((x for x in self._llm_slots if int(x["slot"]) == snum), None)
        if not slot:
            return False
        removed_name = str(slot.get("name") or f"LLM {snum}")
        if not (self._start_hidden and self._db_path is None):
            bk.delete_llm_slot(snum, db_path=self._db_path)
        self._llm_slots = [x for x in self._llm_slots if int(x["slot"]) != snum]
        self._console_hidden_llm_slots.discard(snum)
        self._llm_slot_states.pop(snum, None)
        if self._llm_in_use_slot == snum:
            self._llm_in_use_slot = None
        self._refresh_llm_dropdown()
        self._refresh_context_strip()
        self._refresh_llm_bar()
        self._log_llm_statuses(f"slot_{snum}_removed")
        self.activity_var.set(f"Removed LLM {snum} ({removed_name}) from Console Active Workspace.")
        return True

    @staticmethod
    def _parse_optional_ctx_choice(raw: str) -> int:
        """Parse 'Auto (Recommended)' -> 0 (automatic), or an explicit positive context token count (>= 4096)."""
        s = str(raw or "").strip().lower()
        if not s or s.startswith("auto"):
            return 0
        digits = "".join(ch for ch in s if ch.isdigit())
        return max(4096, min(262144, int(digits))) if digits else 0

    @staticmethod
    def _parse_optional_load_mode(raw: str) -> str:
        s = str(raw or "").strip().lower()
        if "no-mmap" in s or "hybrid" in s or s == "none":
            return "none"
        if "mmap" in s:
            return "mmap"
        return "auto"

    def _apply_console_llm_change(
        self, slot_num: int, name: str, tier: str, provider: str, base_url: str, model: str, api_key: str = "",
        *, ctx_choice: str = "Auto", load_mode_choice: str = "Auto", allowed_lan_running: list[str] | None = None,
    ) -> dict:
        """Persist a quick Console LLM Server/Model change (enforcing localhost/Cloud-only model changes & LAN running-model-only)."""
        slot = next((x for x in self._llm_slots if int(x["slot"]) == int(slot_num)), {})
        sname = (name or "").strip() or f"LLM Slot {slot_num}"
        prov = (provider or "openai").strip().lower()
        clean_tier = (tier or "Local").strip()
        clean_url = (base_url or "").strip()
        clean_model = (model or "").strip()
        old_model = str(slot.get("model") or "").strip()
        old_url = str(slot.get("base_url") or "").strip()
        ctx_override = self._parse_optional_ctx_choice(ctx_choice)
        eff_load_pref = self._parse_optional_load_mode(load_mode_choice)

        cand_cfg = {"slot": int(slot_num), "name": sname, "tier": clean_tier, "provider": prov, "base_url": clean_url, "model": clean_model}
        can_change_model, lock_reason = bk.is_slot_model_changeable(cand_cfg)
        if not can_change_model and old_model and clean_model != old_model:
            # LAN servers cannot have their running model changed; allow switching our local config ONLY to a model already running on the LAN server!
            lan_running = list(allowed_lan_running) if allowed_lan_running is not None else []
            if not lan_running and not self._start_hidden and clean_url:
                try:
                    lan_running = list(bk.get_running_models_on_server(cand_cfg, api_key=api_key, timeout=2.0).get("running") or [])
                except Exception:
                    lan_running = []
            is_running_on_lan = bool(clean_model) and any(bk._model_id_matches(m, clean_model) for m in lan_running)
            if not is_running_on_lan:
                if old_url.rstrip("/").lower() == clean_url.rstrip("/").lower() or str(slot.get("tier") or "").strip().lower() == "lan":
                    self.activity_var.set(lock_reason)
                    if not self._start_hidden:
                        messagebox.showinfo("LAN Server Model Locked", lock_reason, parent=self)
                    clean_model = old_model

        if (api_key or "").strip():
            bk.save_llm_slot_api_key(int(slot_num), prov, api_key.strip(), vault_path=self._vault_path, server_name=sname)
        save_ctx = ctx_override if ctx_override > 0 else int(slot.get("context_window") or 32768)
        saved = bk.save_llm_slot(
            int(slot_num), sname, clean_tier, prov, clean_url, clean_model,
            save_ctx, int(slot.get("max_tokens") or 16384), True, db_path=self._db_path,
        )
        if any(int(x["slot"]) == int(slot_num) for x in self._llm_slots):
            self._llm_slots = [saved if int(x["slot"]) == int(slot_num) else x for x in self._llm_slots]
        else:
            self._llm_slots = sorted([*self._llm_slots, saved], key=lambda x: int(x["slot"]))
        self._console_hidden_llm_slots.discard(int(slot_num))
        root = Path((self.port_dir_v.get().strip() if hasattr(self, "port_dir_v") else "") or str(IDE_ROOT))
        is_pllm = pllm.is_portable_llm_slot(saved, root)
        needs_pllm_restart = False
        if is_pllm:
            try:
                old_man = pllm.load_manifest(root)
                if int(old_man.get("ctx_override") or 0) != ctx_override or str(old_man.get("load_mode") or "auto").strip().lower() != eff_load_pref:
                    needs_pllm_restart = True
                if not self._start_hidden:
                    pllm.save_manifest(root, {"ctx_override": ctx_override, "load_mode": eff_load_pref})
            except Exception:
                pass
        # Localhost LLM model switch: ALWAYS unload currently running model(s) before loading the new model
        if not self._start_hidden and can_change_model and bk.is_localhost_url(clean_url) and clean_model:
            if is_pllm:
                m_fname, m_port = pllm.resolve_slot_local_llm_target(saved, root)
                eff_port = int(m_port or pllm.load_manifest(root).get("port") or pllm.DEFAULT_PORT)
                if m_fname:
                    try:
                        pllm.save_manifest(root, {"active_model": m_fname, "active_alias": clean_model or Path(m_fname).stem, "port": eff_port})
                    except Exception:
                        pass
                if pllm.llama_server_exe(root).is_file():
                    self.activity_var.set(f"Unloading previous localhost model & loading {clean_model}...")
                    def _sync_local_srv(force_restart=needs_pllm_restart):
                        try:
                            unloaded = bk.unload_localhost_llm_models(saved, exclude_model=clean_model, portable_root=root)
                            if unloaded:
                                self._q.put(("act", f"Unloaded previous localhost model(s): {', '.join(unloaded)}"))
                            live_list = bk.fetch_openai_models(clean_url or f"http://127.0.0.1:{eff_port}/v1", "", timeout=1.5)
                            if force_restart or (clean_model not in live_list):
                                pllm.stop_portable_llm(root, port=eff_port)
                                msg_s = pllm.start_portable_llm(root, model_filename=m_fname, port=eff_port)
                                self._started_portable_llm = True
                                self._q.put(("act", f"LocalLLM restarted with {clean_model}: {msg_s}"))
                            ok_ld, ld_msg = pllm.load_llama_model(eff_port, clean_model, portable_root=root, wait_sec=240.0)
                            self._q.put(("local_llm_toggle_done", (int(slot_num), "started", ok_ld, ld_msg)))
                        except Exception as ex_s:
                            self._q.put(("local_llm_toggle_done", (int(slot_num), "started", False, str(ex_s))))
                    threading.Thread(target=_sync_local_srv, daemon=True).start()
            else:
                def _unload_other_local():
                    try:
                        unloaded = bk.unload_localhost_llm_models(saved, exclude_model=clean_model, portable_root=root)
                        if unloaded:
                            self._q.put(("act", f"Unloaded previous localhost model(s): {', '.join(unloaded)}"))
                    except Exception:
                        pass
                threading.Thread(target=_unload_other_local, daemon=True).start()
        if not self._start_hidden:
            self._llm_slot_states[int(slot_num)] = ("gray", "Checking, please wait...")
        self._style_llm_toggle(int(slot_num))
        self._refresh_llm_dropdown()
        self._refresh_context_strip()
        if not self._start_hidden:
            self._sync_embedded_cline_llm(restart_if_running=True)
        self._probe_all_llm_slots(force=True)
        return saved

    def _open_chat_url(self, url: str) -> bool:
        """Open an LLM server's web chat interface URL in the user's default browser."""
        u = (url or "").strip()
        if not u.lower().startswith(("http://", "https://")):
            return False
        try:
            webbrowser.open(u)
            self.activity_var.set(f"Opened Chat UI: {u}")
            return True
        except Exception as ex:
            self.activity_var.set(f"Could not open Chat UI ({u}): {ex}")
            return False

    def _change_console_llm_slot(self, slot_num: int, *, is_new: bool = False) -> None:
        """Open a quick Console dialog to add or change an LLM slot's Server/Model."""
        snum_i = int(slot_num)
        if is_new:
            slot = {"slot": snum_i, "name": "", "tier": "Local", "provider": "openai", "base_url": "", "model": ""}
        else:
            slot = next((x for x in self._llm_slots if int(x["slot"]) == snum_i), None)
            if not slot:
                return
        if not self._known_llm_servers:
            try:
                self._known_llm_servers = bk.discover_active_llm_servers(
                    portable_root=Path(self.port_dir_v.get().strip() or str(bk.IDE_ROOT)) if hasattr(self, "port_dir_v") else bk.IDE_ROOT,
                    db_path=self._db_path,
                    slots=self._llm_slots,
                    probe_live=False,
                    include_cloud_catalog=True,
                    scan_network=False,
                )
            except Exception:
                self._known_llm_servers = []
        dlg = ttk.Frame(self._console_inline_host, padding=10)
        hdr = tk.Frame(dlg, bg=UI_HDR_BG, bd=1, relief="groove")
        hdr.pack(fill="x", pady=(0, 6))
        hdr_title = f"Add New LLM {snum_i} — Server & Model" if is_new else f"LLM {snum_i} Setup — Server & Model"
        tk.Label(
            hdr, text=hdr_title, bg=UI_HDR_BG, fg="#000000",
            font=("Segoe UI", 9, "bold"), anchor="w", padx=8, pady=3,
        ).pack(side="left", fill="x", expand=True)
        ttk.Button(hdr, text="Back / Cancel", command=self._close_console_inline_panel).pack(side="right", padx=4, pady=2)
        frm = ttk.Frame(dlg, padding=6)
        frm.pack(fill="both", expand=True)
        frm.columnconfigure(1, weight=1)

        _root_llm = Path((self.port_dir_v.get().strip() if hasattr(self, "port_dir_v") else "") or str(IDE_ROOT))
        cur_name = str(slot.get("name") or "").strip()
        cur_tier = str(slot.get("tier") or "Local").strip()
        cur_prov = str(slot.get("provider") or "openai").strip().lower() or "openai"
        cur_url = str(slot.get("base_url") or "").strip()
        cur_mdl = str(slot.get("model") or "").strip()

        # Build clean LLM Server dropdown: discovered Local/LAN servers + 4 structured setup modes (i-iv)
        local_lan_servers = [
            x for x in self._known_llm_servers
            if str(x.get("name") or "").strip()
            and str(x.get("name") or "").strip().lower() != "custom"
            and str(x.get("tier") or "Local").strip().lower() != "cloud"
        ]
        srv_names: list[str] = []
        for x in local_lan_servers:
            nm_x = str(x.get("name") or "").strip()
            if nm_x and nm_x not in srv_names:
                srv_names.append(nm_x)
        if cur_name and cur_tier.lower() != "cloud" and cur_name not in srv_names:
            srv_names.insert(0, cur_name)
        for opt in LLM_SRV_SPECIAL_OPTS:
            if opt not in srv_names:
                srv_names.append(opt)

        init_major = _match_major_internet_provider(cur_name, cur_prov, cur_url) if cur_tier.lower() == "cloud" else ""
        if cur_tier.lower() == "cloud":
            init_srv_choice = LLM_SRV_OPT_MAJOR_CLOUD if init_major else LLM_SRV_OPT_MANUAL_CLOUD
        elif is_new:
            init_srv_choice = srv_names[0] if srv_names else LLM_SRV_OPT_DEPLOY_LOCAL
        else:
            init_srv_choice = cur_name or (srv_names[0] if srv_names else LLM_SRV_OPT_MANUAL_LOCAL_LAN)

        srv_choice_v = tk.StringVar(value=init_srv_choice)
        cloud_sub_v = tk.StringVar(value=(init_major or next(iter(MAJOR_INTERNET_LLM_PROVIDERS))))
        name_v = tk.StringVar(value=cur_name)
        tier_v = tk.StringVar(value=cur_tier or "Local")
        prov_v = tk.StringVar(value=cur_prov)
        url_v = tk.StringVar(value=cur_url)
        mdl_v = tk.StringVar(value=cur_mdl)
        key_v = tk.StringVar(value="")
        local_llm_dir_v = tk.StringVar(value=str(pllm.portable_llm_dir(_root_llm)))
        deploy_local_mode = [False]
        deploy_busy = [False]
        st_v = tk.StringVar(
            value=(
                "Select a discovered Server, Deploy LocalLLM, Major Internet Provider, or Manual entry, then click Add LLM."
                if is_new
                else "Choose a Server and Model, then click Apply."
            )
        )

        # Row 0: LLM Server selector (discovered Local/LAN + Deploy LocalLLM + Manual Local/LAN + Major Internet Providers + Manual Internet)
        ttk.Label(frm, text="LLM Server:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", pady=3)
        srv_cb = ttk.Combobox(frm, textvariable=srv_choice_v, values=srv_names, width=44)
        srv_cb.grid(row=0, column=1, columnspan=2, sticky="ew", padx=(6, 0), pady=3)

        # Row 1 (contextual sub-row — only one shown at a time):
        #   a) LocalLLM Folder + Browse + Deploy (ONLY for LocalLLM)
        #   b) Major Provider curated sub-list (ONLY for Internet Hosted LLM Provider)
        #   c) Server Name entry (ONLY for Manual Local/LAN or Manual Internet Provider)
        local_dir_lbl = ttk.Label(frm, text="LocalLLM Folder:", font=("Segoe UI", 9, "bold"))
        local_dir_row = ttk.Frame(frm)
        local_dir_ent = ttk.Entry(local_dir_row, textvariable=local_llm_dir_v)
        local_dir_ent.pack(side="left", fill="x", expand=True)

        cloud_sub_lbl = ttk.Label(frm, text="Major Provider:", font=("Segoe UI", 9, "bold"))
        cloud_sub_cb = ttk.Combobox(
            frm, textvariable=cloud_sub_v, values=list(MAJOR_INTERNET_LLM_PROVIDERS.keys()),
            state="readonly", width=42,
        )

        manual_name_lbl = ttk.Label(frm, text="Server Name:", font=("Segoe UI", 9, "bold"))
        manual_name_ent = ttk.Entry(frm, textvariable=name_v)

        ttk.Label(frm, text="Tier / Provider:").grid(row=2, column=0, sticky="w", pady=3)
        tp = ttk.Frame(frm)
        tp.grid(row=2, column=1, columnspan=2, sticky="ew", padx=(6, 0), pady=3)
        ttk.Combobox(tp, textvariable=tier_v, values=("Local", "LAN", "Cloud"), state="readonly", width=10).pack(side="left")
        ttk.Combobox(tp, textvariable=prov_v, values=("openai", "anthropic", "gemini", "ollama"), state="readonly", width=12).pack(side="left", padx=(6, 0))
        ttk.Label(frm, text="Chat URL:", font=("Segoe UI", 9, "bold")).grid(row=3, column=0, sticky="w", pady=3)
        chat_url_holder: list[str] = [""]
        chat_link_lbl = tk.Label(
            frm, text="Not available", bg=UI_BG, fg="#6c757d",
            font=("Segoe UI", 9), anchor="w", cursor="", padx=6, pady=2,
            highlightthickness=0, highlightbackground="#93c5fd",
        )
        chat_link_lbl.grid(row=3, column=1, columnspan=2, sticky="w", padx=(6, 0), pady=3)
        chat_link_lbl.bind("<Button-1>", lambda _e: self._open_chat_url(chat_url_holder[0]) if chat_url_holder[0] else None)
        chat_link_lbl.bind("<Enter>", lambda _e: chat_link_lbl.configure(bg="#dbeafe", fg="#1e40af") if chat_url_holder[0] else None, add="+")
        chat_link_lbl.bind("<Leave>", lambda _e: chat_link_lbl.configure(bg="#e8f0fe", fg="#1d4ed8") if chat_url_holder[0] else None, add="+")
        ttk.Label(frm, text="API URL:").grid(row=4, column=0, sticky="w", pady=3)
        url_ent = ttk.Entry(frm, textvariable=url_v)
        url_ent.grid(row=4, column=1, columnspan=2, sticky="ew", padx=(6, 0), pady=3)
        ttk.Label(frm, text="Model:", font=("Segoe UI", 9, "bold")).grid(row=5, column=0, sticky="w", pady=3)
        mdl_cb = ttk.Combobox(frm, textvariable=mdl_v, width=34)
        mdl_cb.grid(row=5, column=1, sticky="ew", padx=(6, 4), pady=3)

        def _refresh_chat_url_link(*_a, probe_bg: bool = False) -> None:
            cfg_c = {
                "slot": int(slot_num), "name": name_v.get().strip(),
                "tier": tier_v.get().strip(), "provider": prov_v.get().strip().lower() or "openai",
                "base_url": url_v.get().strip(),
            }
            cu = bk.resolve_llm_chat_url(cfg_c, probe_webui=False)
            chat_url_holder[0] = cu
            if cu:
                chat_link_lbl.configure(
                    text=f"{cu}  \u2197", bg="#e8f0fe", fg="#1d4ed8",
                    font=("Segoe UI", 9, "bold", "underline"), cursor="hand2",
                    highlightthickness=1, highlightbackground="#93c5fd",
                )
                self._bind_hover(chat_link_lbl, f"Open web chat interface in browser: {cu}")
            else:
                chat_link_lbl.configure(
                    text="Not available", bg=UI_BG, fg="#6c757d",
                    font=("Segoe UI", 9), cursor="", highlightthickness=0,
                )
                self._bind_hover(chat_link_lbl, "No browser chat interface detected for this LLM server.")
                if probe_bg and cfg_c["base_url"] and not self._start_hidden:
                    def _bg_cu(snap=dict(cfg_c)) -> None:
                        found_u = bk.resolve_llm_chat_url(snap, probe_webui=True)
                        if found_u and not self._closing:
                            try:
                                self.after(0, lambda u=found_u: _refresh_chat_url_link(probe_bg=False) if dlg.winfo_exists() else None)
                            except (tk.TclError, RuntimeError):
                                pass
                    threading.Thread(target=_bg_cu, daemon=True).start()

        lan_running_holder: list[list[str]] = [[]]

        def _sync_model_lock(*_a) -> bool:
            cfg_now = {
                "slot": int(slot_num), "name": name_v.get().strip(),
                "tier": tier_v.get().strip(), "provider": prov_v.get().strip().lower() or "openai",
                "base_url": url_v.get().strip(),
            }
            _refresh_chat_url_link(probe_bg=True)
            ok_chg, why_lock = bk.is_slot_model_changeable(cfg_now)
            if ok_chg:
                mdl_cb.configure(state="normal")
                fetch_btn.configure(state="normal", text="Fetch")
            else:
                fetch_btn.configure(state="normal", text="Running")
                if lan_running_holder[0]:
                    mdl_cb.configure(values=lan_running_holder[0], state="readonly")
                    st_v.set(
                        f"LAN server: choose from {len(lan_running_holder[0])} currently running model(s) only (server model cannot be changed)."
                    )
                else:
                    mdl_cb.configure(state="disabled")
                    st_v.set(why_lock)
            return ok_chg

        def _fetch() -> None:
            ok_chg = _sync_model_lock()
            if self._start_hidden:
                return
            st_v.set("Fetching models from server..." if ok_chg else "Checking currently running model(s) on LAN server...")
            cfg = {"slot": int(slot_num), "name": name_v.get().strip(), "provider": prov_v.get().strip().lower() or "openai", "base_url": url_v.get().strip(), "tier": tier_v.get().strip()}
            k = key_v.get().strip()
            def _w() -> None:
                try:
                    if ok_chg:
                        mdls = bk.fetch_slot_models(cfg, api_key=k)
                    else:
                        rm = bk.get_running_models_on_server(cfg, api_key=k, timeout=2.5)
                        mdls = list(rm.get("running") or [])
                except Exception as exc:
                    if not self._closing:
                        try:
                            self.after(0, lambda e=exc: st_v.set(f"Fetch failed: {e}") if dlg.winfo_exists() else None)
                        except (tk.TclError, RuntimeError):
                            pass
                    return
                def _ok() -> None:
                    if dlg.winfo_exists():
                        if not ok_chg:
                            lan_running_holder[0] = list(mdls)
                            if mdls:
                                mdl_cb.configure(values=mdls, state="readonly")
                                if mdl_v.get().strip() not in mdls:
                                    mdl_v.set(mdls[0])
                                st_v.set(f"LAN server running {len(mdls)} model(s) — select one to use (server model cannot be changed).")
                            else:
                                mdl_cb.configure(values=[], state="disabled")
                                st_v.set("No model currently running on this LAN server (models cannot be changed on LAN servers).")
                            return
                        mdl_cb.configure(values=mdls)
                        if mdls and mdl_v.get().strip() not in mdls:
                            mdl_v.set(mdls[0])
                        if _sync_model_lock():
                            st_v.set(f"Loaded {len(mdls)} model(s)." if mdls else "No models returned; enter model ID manually.")
                if not self._closing:
                    try:
                        self.after(0, _ok)
                    except (tk.TclError, RuntimeError):
                        pass
            threading.Thread(target=_w, daemon=True).start()

        fetch_btn = ttk.Button(frm, text="Fetch", command=_fetch, width=8)
        fetch_btn.grid(row=5, column=2, sticky="e", pady=3)
        api_key_lbl = ttk.Label(frm, text="API Key (opt.):")
        api_key_lbl.grid(row=6, column=0, sticky="w", pady=3)
        key_ent = ttk.Entry(frm, textvariable=key_v, show="*")
        key_ent.grid(row=6, column=1, columnspan=2, sticky="ew", padx=(6, 0), pady=3)

        # Row 7: Optional Advanced Tuning (defaults to Auto — non-technical users can ignore completely)
        _man_llm = pllm.load_manifest(_root_llm) if pllm.is_portable_llm_slot(slot, _root_llm) else {}
        _init_ctx_ov = int(_man_llm.get("ctx_override") or 0)
        _init_lm = str(_man_llm.get("load_mode") or "auto").strip().lower()
        _lm_label_map = {"auto": "Auto (Recommended)", "none": "Fast Hybrid (no-mmap)", "mmap": "Memory-Mapped (mmap)"}
        ctx_v = tk.StringVar(value=(str(_init_ctx_ov) if _init_ctx_ov > 0 else "Auto (Recommended)"))
        lm_v = tk.StringVar(value=_lm_label_map.get(_init_lm, "Auto (Recommended)"))
        ttk.Label(frm, text="Context / Load:").grid(row=7, column=0, sticky="w", pady=3)
        adv_row = ttk.Frame(frm)
        adv_row.grid(row=7, column=1, columnspan=2, sticky="ew", padx=(6, 0), pady=3)
        ctx_cb = ttk.Combobox(
            adv_row, textvariable=ctx_v,
            values=("Auto (Recommended)", "16384", "32768", "65536", "98304", "131072"),
            width=18,
        )
        ctx_cb.pack(side="left")
        self._bind_hover(ctx_cb, "Leave on Auto for hardware-optimized context (expands automatically), or enter/pick a manual token window.")
        lm_lbl = ttk.Label(adv_row, text="Load:")
        lm_cb = ttk.Combobox(
            adv_row, textvariable=lm_v,
            values=("Auto (Recommended)", "Fast Hybrid (no-mmap)", "Memory-Mapped (mmap)"),
            state="readonly", width=21,
        )
        self._bind_hover(lm_cb, "LocalLLM memory load mode. Auto uses Fast Hybrid (--load-mode none) when spilling to CPU RAM, else mmap.")

        def _on_picker_model_ready(alias: str, fname: str) -> None:
            mdl_v.set(alias)
            try:
                cur_vals = list(mdl_cb.cget("values") or ())
                if alias not in cur_vals:
                    mdl_cb.configure(values=[alias] + cur_vals)
            except Exception:
                pass
            st_v.set(f"Model ready: '{alias}' ({fname}). Click Apply to start & verify LocalLLM.")

        import ui_views as _hsu
        picker_frame = _hsu.LocalLLMModelPickerFrame(
            frm, app_root=_root_llm, on_model_ready=_on_picker_model_ready,
            allow_network=(not self._start_hidden),
        )

        def _apply_local_llm_folder(folder_path: str | Path) -> dict:
            raw_p = str(folder_path or "").strip()
            if not raw_p:
                return {"ok": False, "detail": "No folder selected."}
            res_ex = pllm.configure_existing_local_llm_dir(_root_llm, raw_p)
            if res_ex.get("ok"):
                eff_dir = str(res_ex["local_llm_dir"])
                local_llm_dir_v.set(eff_dir)
                port_ex = int(res_ex.get("port") or pllm.DEFAULT_PORT)
                name_v.set(f"LocalLLM (llama-server :{port_ex})")
                tier_v.set("Local")
                prov_v.set("openai")
                url_v.set(f"http://127.0.0.1:{port_ex}/v1")
                aliases = [str(m.get("alias") or Path(str(m.get("filename") or "")).stem) for m in (res_ex.get("models") or [])]
                if aliases:
                    mdl_cb.configure(values=aliases)
                    if res_ex.get("active_alias") or aliases[0]:
                        mdl_v.set(str(res_ex.get("active_alias") or aliases[0]))
                try:
                    picker_frame.refresh_recommendations()
                except Exception:
                    pass
                st_v.set(f"LocalLLM folder set: {eff_dir} ({len(aliases)} GGUF model(s)). Click Apply to save.")
                _sync_adv_visibility()
                return res_ex
            try:
                tgt_p = pllm.set_local_llm_dir_override(_root_llm, raw_p)
                local_llm_dir_v.set(str(tgt_p))
                deploy_local_mode[0] = True
                port_d = int(pllm.load_manifest(_root_llm).get("port") or pllm.DEFAULT_PORT)
                if not name_v.get().strip().lower().startswith("localllm"):
                    name_v.set(f"LocalLLM (llama-server :{port_d})")
                tier_v.set("Local")
                prov_v.set("openai")
                if not url_v.get().strip():
                    url_v.set(f"http://127.0.0.1:{port_d}/v1")
                st_v.set(f"LocalLLM target folder set to {tgt_p} (click 'Deploy LocalLLM' to install here).")
                _sync_adv_visibility()
                return {"ok": True, "installed": False, "local_llm_dir": str(tgt_p)}
            except Exception as ex_d:
                st_v.set(f"Could not set LocalLLM folder: {ex_d}")
                return {"ok": False, "detail": str(ex_d)}

        def _browse_local_llm_dir() -> None:
            init_d = local_llm_dir_v.get().strip() or str(_root_llm)
            picked = filedialog.askdirectory(
                parent=self, title="Select LocalLLM Server Folder",
                initialdir=(init_d if Path(init_d).is_dir() else str(_root_llm)),
            )
            if picked:
                _apply_local_llm_folder(picked)

        def _deploy_local_llm_now() -> None:
            if deploy_busy[0] or self._start_hidden:
                return
            if local_llm_dir_v.get().strip():
                try:
                    pllm.set_local_llm_dir_override(_root_llm, local_llm_dir_v.get().strip())
                except Exception:
                    pass
            deploy_busy[0] = True
            deploy_local_btn.configure(state="disabled", text="Deploying...")
            browse_local_btn.configure(state="disabled")
            st_v.set(f"Deploying LocalLLM into {pllm.portable_llm_dir(_root_llm)}...")
            try:
                picker_frame.progress.configure(value=15)
            except Exception:
                pass

            def _dep_worker() -> None:
                try:
                    pllm.install_portable_llm_bundle(
                        _root_llm,
                        log=lambda m: (self.after(0, lambda s=str(m): st_v.set(s[:160]) if dlg.winfo_exists() else None) if not self._closing else None),
                    )
                    ok_dep = pllm.llama_server_exe(_root_llm).is_file()
                    port_d = int(pllm.load_manifest(_root_llm).get("port") or pllm.DEFAULT_PORT)
                    def _done_d() -> None:
                        deploy_busy[0] = False
                        if not dlg.winfo_exists():
                            return
                        browse_local_btn.configure(state="normal")
                        deploy_local_btn.configure(state="normal", text="Deploy LocalLLM")
                        try:
                            picker_frame.progress.configure(value=(100 if ok_dep else 0))
                        except Exception:
                            pass
                        if ok_dep:
                            local_llm_dir_v.set(str(pllm.portable_llm_dir(_root_llm)))
                            name_v.set(f"LocalLLM (llama-server :{port_d})")
                            tier_v.set("Local")
                            prov_v.set("openai")
                            url_v.set(f"http://127.0.0.1:{port_d}/v1")
                            st_v.set("LocalLLM deployed! Pick or download a model below, then click Apply.")
                            try:
                                picker_frame.refresh_recommendations()
                            except Exception:
                                pass
                            _sync_adv_visibility()
                        else:
                            st_v.set("Deployment finished but llama-server was not found.")
                    if not self._closing:
                        self.after(0, _done_d)
                except Exception as ex_dep:
                    if not self._closing:
                        self.after(0, lambda e=ex_dep: (
                            deploy_busy.__setitem__(0, False),
                            browse_local_btn.configure(state="normal") if dlg.winfo_exists() else None,
                            deploy_local_btn.configure(state="normal", text="Deploy LocalLLM") if dlg.winfo_exists() else None,
                            st_v.set(f"LocalLLM deployment failed: {e}") if dlg.winfo_exists() else None,
                        ))

            threading.Thread(target=_dep_worker, daemon=True).start()

        browse_local_btn = ttk.Button(local_dir_row, text="Browse...", command=_browse_local_llm_dir, width=10)
        browse_local_btn.pack(side="left", padx=(6, 0))
        deploy_local_btn = ttk.Button(local_dir_row, text="Deploy LocalLLM", command=_deploy_local_llm_now, width=16)

        def _is_local_llm_selected() -> bool:
            if deploy_local_mode[0] or srv_choice_v.get().strip() == LLM_SRV_OPT_DEPLOY_LOCAL:
                return True
            if srv_choice_v.get().strip() in (LLM_SRV_OPT_MANUAL_LOCAL_LAN, LLM_SRV_OPT_MAJOR_CLOUD, LLM_SRV_OPT_MANUAL_CLOUD):
                return False
            cfg_adv = {
                "slot": int(slot_num), "name": name_v.get().strip(),
                "tier": tier_v.get().strip(), "provider": prov_v.get().strip().lower() or "openai",
                "base_url": url_v.get().strip(),
            }
            return bool(pllm.is_portable_llm_slot(cfg_adv, _root_llm))

        def _sync_adv_visibility(*_a) -> None:
            choice_now = srv_choice_v.get().strip()
            is_local_llm = _is_local_llm_selected()
            is_major_cloud = (choice_now == LLM_SRV_OPT_MAJOR_CLOUD)
            is_manual_entry = choice_now in (LLM_SRV_OPT_MANUAL_LOCAL_LAN, LLM_SRV_OPT_MANUAL_CLOUD)
            is_cloud_tier = (tier_v.get().strip().lower() == "cloud") or is_major_cloud or (choice_now == LLM_SRV_OPT_MANUAL_CLOUD)

            for w_h in (local_dir_lbl, local_dir_row, cloud_sub_lbl, cloud_sub_cb, manual_name_lbl, manual_name_ent):
                if w_h.winfo_manager():
                    w_h.grid_forget()
            if is_local_llm:
                local_dir_lbl.grid(row=1, column=0, sticky="w", pady=3)
                local_dir_row.grid(row=1, column=1, columnspan=2, sticky="ew", padx=(6, 0), pady=3)
                exe_ready = pllm.llama_server_exe(_root_llm).is_file()
                if (not exe_ready) or choice_now == LLM_SRV_OPT_DEPLOY_LOCAL:
                    if not deploy_local_btn.winfo_manager():
                        deploy_local_btn.pack(side="left", padx=(6, 0))
                    deploy_local_btn.configure(text=("Deploy / Update" if exe_ready else "Deploy LocalLLM"))
                elif deploy_local_btn.winfo_manager():
                    deploy_local_btn.pack_forget()
            elif is_major_cloud:
                cloud_sub_lbl.grid(row=1, column=0, sticky="w", pady=3)
                cloud_sub_cb.grid(row=1, column=1, columnspan=2, sticky="ew", padx=(6, 0), pady=3)
            elif is_manual_entry:
                manual_name_lbl.grid(row=1, column=0, sticky="w", pady=3)
                manual_name_ent.grid(row=1, column=1, columnspan=2, sticky="ew", padx=(6, 0), pady=3)

            api_key_lbl.configure(text=("API Key (Credentials):" if is_cloud_tier else "API Key (opt.):"))
            if is_local_llm:
                if not lm_lbl.winfo_manager():
                    lm_lbl.pack(side="left", padx=(10, 4))
                if not lm_cb.winfo_manager():
                    lm_cb.pack(side="left")
                if not picker_frame.winfo_manager():
                    picker_frame.grid(row=8, column=0, columnspan=3, sticky="ew", pady=(6, 4))
            else:
                if lm_lbl.winfo_manager():
                    lm_lbl.pack_forget()
                if lm_cb.winfo_manager():
                    lm_cb.pack_forget()
                if picker_frame.winfo_manager():
                    picker_frame.grid_forget()

        def _apply_major_cloud_choice(_e=None) -> None:
            sel_p = cloud_sub_v.get().strip()
            if sel_p not in MAJOR_INTERNET_LLM_PROVIDERS:
                return
            mpv, mbu, mdef = MAJOR_INTERNET_LLM_PROVIDERS[sel_p]
            deploy_local_mode[0] = False
            name_v.set(sel_p)
            tier_v.set("Cloud")
            prov_v.set(mpv)
            url_v.set(mbu)
            mdl_v.set(mdef)
            _sync_adv_visibility()
            _sync_model_lock()
            has_k = bool(bk.get_llm_slot_api_key(int(slot_num), mpv, vault_path=self._vault_path, server_name=sel_p))
            st_v.set(
                f"{sel_p} selected — API key already stored in DPAPI vault (leave blank to keep)."
                if has_k
                else f"{sel_p} selected — enter your API key (DPAPI encrypted), then click {'Add LLM' if is_new else 'Apply'}."
            )

        def _pick(_e=None) -> None:
            sel = srv_choice_v.get().strip()
            if sel == LLM_SRV_OPT_DEPLOY_LOCAL:
                deploy_local_mode[0] = True
                port_d = int(pllm.load_manifest(_root_llm).get("port") or pllm.DEFAULT_PORT)
                local_llm_dir_v.set(str(pllm.portable_llm_dir(_root_llm)))
                name_v.set(f"LocalLLM (llama-server :{port_d})")
                tier_v.set("Local")
                prov_v.set("openai")
                url_v.set(f"http://127.0.0.1:{port_d}/v1")
                _sync_adv_visibility()
                _sync_model_lock()
                st_v.set(
                    "LocalLLM installed — browse folder, click 'Deploy / Update', or pick a model below."
                    if pllm.llama_server_exe(_root_llm).is_file()
                    else "Choose a LocalLLM Folder and click 'Deploy LocalLLM' to install llama-server."
                )
                return
            if sel == LLM_SRV_OPT_MANUAL_LOCAL_LAN:
                deploy_local_mode[0] = False
                if name_v.get().strip() in LLM_SRV_SPECIAL_OPTS or name_v.get().strip().lower().startswith("localllm"):
                    name_v.set("")
                if tier_v.get().strip().lower() == "cloud":
                    tier_v.set("Local")
                if prov_v.get().strip().lower() not in ("openai", "ollama"):
                    prov_v.set("openai")
                if url_v.get().strip().startswith("https://api.") or not url_v.get().strip():
                    url_v.set("http://127.0.0.1:1234/v1")
                _sync_adv_visibility()
                _sync_model_lock()
                st_v.set("Enter Server Name, API URL (localhost or LAN IP), and Model (or click Fetch).")
                return
            if sel == LLM_SRV_OPT_MAJOR_CLOUD:
                deploy_local_mode[0] = False
                _apply_major_cloud_choice()
                return
            if sel == LLM_SRV_OPT_MANUAL_CLOUD:
                deploy_local_mode[0] = False
                if name_v.get().strip() in LLM_SRV_SPECIAL_OPTS or name_v.get().strip() in MAJOR_INTERNET_LLM_PROVIDERS:
                    name_v.set("")
                tier_v.set("Cloud")
                if prov_v.get().strip().lower() not in ("openai", "anthropic", "gemini", "ollama"):
                    prov_v.set("openai")
                if bk.is_localhost_url(url_v.get().strip()):
                    url_v.set("")
                _sync_adv_visibility()
                _sync_model_lock()
                st_v.set("Enter custom Internet LLM Provider name, API URL, Model ID, and API Key credentials (DPAPI).")
                return
            deploy_local_mode[0] = False
            name_v.set(sel)
            srv = next((x for x in self._known_llm_servers if str(x.get("name") or "").strip().lower() == sel.lower()), None)
            if srv:
                tier_v.set(str(srv.get("tier") or tier_v.get()))
                prov_v.set(str(srv.get("provider") or "openai"))
                url_v.set(str(srv.get("base_url") or ""))
                if srv.get("model"):
                    mdl_v.set(str(srv.get("model")))
                if pllm.is_portable_llm_slot(srv, _root_llm):
                    local_llm_dir_v.set(str(pllm.portable_llm_dir(_root_llm)))
                _sync_adv_visibility()
                if _sync_model_lock():
                    _fetch()
            else:
                _sync_adv_visibility()
                _sync_model_lock()

        def _on_url_changed(*_a) -> None:
            if srv_choice_v.get().strip() == LLM_SRV_OPT_MANUAL_LOCAL_LAN:
                u_now = url_v.get().strip()
                if u_now.lower().startswith(("http://", "https://")):
                    if bk.is_localhost_url(u_now) and tier_v.get().strip() != "Local":
                        tier_v.set("Local")
                    elif (not bk.is_localhost_url(u_now)) and tier_v.get().strip() == "Local":
                        tier_v.set("LAN")
            _sync_model_lock()
            _sync_adv_visibility()

        def _on_srv_choice_typed(*_a) -> None:
            sv = srv_choice_v.get().strip()
            if sv and sv not in LLM_SRV_SPECIAL_OPTS and sv != name_v.get().strip():
                name_v.set(sv)

        srv_cb.bind("<<ComboboxSelected>>", _pick)
        cloud_sub_cb.bind("<<ComboboxSelected>>", _apply_major_cloud_choice)
        srv_choice_v.trace_add("write", _on_srv_choice_typed)
        name_v.trace_add("write", lambda *_a: (_refresh_chat_url_link(probe_bg=False), _sync_adv_visibility()))
        prov_v.trace_add("write", lambda *_a: _refresh_chat_url_link(probe_bg=False))
        tier_v.trace_add("write", lambda *_a: (_sync_model_lock(), _sync_adv_visibility()))
        url_v.trace_add("write", _on_url_changed)
        ttk.Label(frm, textvariable=st_v, foreground="#495057", font=("Segoe UI", 8)).grid(row=9, column=0, columnspan=3, sticky="w", pady=(6, 4))

        def _apply() -> None:
            if is_new:
                if not mdl_v.get().strip():
                    st_v.set("Please select or enter a Model name before adding.")
                    return
                listed_ids = {int(x["slot"]) for x in self._get_listed_llm_slots()}
                if snum_i not in listed_ids and len(listed_ids) >= self.MAX_LISTED_LLMS:
                    st_v.set(f"Maximum of {self.MAX_LISTED_LLMS} LLM Servers / Models are already listed.")
                    return
            eff_name = name_v.get().strip()
            if not eff_name or eff_name in LLM_SRV_SPECIAL_OPTS:
                if srv_choice_v.get().strip() == LLM_SRV_OPT_MAJOR_CLOUD:
                    eff_name = cloud_sub_v.get().strip()
                elif _is_local_llm_selected():
                    eff_name = f"LocalLLM (llama-server :{int(pllm.load_manifest(_root_llm).get('port') or pllm.DEFAULT_PORT)})"
                else:
                    eff_name = f"LLM {snum_i}"
            if _is_local_llm_selected() and local_llm_dir_v.get().strip():
                typed_dir = local_llm_dir_v.get().strip()
                if typed_dir != str(pllm.portable_llm_dir(_root_llm)) and Path(typed_dir).expanduser().is_dir():
                    _apply_local_llm_folder(typed_dir)
            bk.invalidate_slot_inference_cache(int(slot_num))
            self._apply_console_llm_change(
                slot_num, eff_name, tier_v.get(), prov_v.get(), url_v.get(), mdl_v.get(), key_v.get(),
                ctx_choice=ctx_v.get(), load_mode_choice=lm_v.get(),
                allowed_lan_running=(lan_running_holder[0] if lan_running_holder[0] else None),
            )
            self._close_console_inline_panel()

        bf = ttk.Frame(frm)
        bf.grid(row=10, column=0, columnspan=3, sticky="e", pady=(8, 0))
        ttk.Button(bf, text=("Add LLM" if is_new else "Apply"), command=_apply, width=10).pack(side="left", padx=(0, 6))
        ttk.Button(bf, text="Cancel", command=self._close_console_inline_panel, width=10).pack(side="left")
        dlg._is_new = is_new  # type: ignore[attr-defined]
        dlg._slot_num = snum_i  # type: ignore[attr-defined]
        dlg._srv_cb = srv_cb  # type: ignore[attr-defined]
        dlg._srv_choice_v = srv_choice_v  # type: ignore[attr-defined]
        dlg._srv_pick_fn = _pick  # type: ignore[attr-defined]
        dlg._cloud_sub_lbl = cloud_sub_lbl  # type: ignore[attr-defined]
        dlg._cloud_sub_cb = cloud_sub_cb  # type: ignore[attr-defined]
        dlg._cloud_sub_v = cloud_sub_v  # type: ignore[attr-defined]
        dlg._cloud_pick_fn = _apply_major_cloud_choice  # type: ignore[attr-defined]
        dlg._local_dir_lbl = local_dir_lbl  # type: ignore[attr-defined]
        dlg._local_dir_row = local_dir_row  # type: ignore[attr-defined]
        dlg._local_llm_dir_v = local_llm_dir_v  # type: ignore[attr-defined]
        dlg._apply_local_llm_folder_fn = _apply_local_llm_folder  # type: ignore[attr-defined]
        dlg._browse_local_btn = browse_local_btn  # type: ignore[attr-defined]
        dlg._deploy_local_btn = deploy_local_btn  # type: ignore[attr-defined]
        dlg._manual_name_lbl = manual_name_lbl  # type: ignore[attr-defined]
        dlg._manual_name_ent = manual_name_ent  # type: ignore[attr-defined]
        dlg._api_key_lbl = api_key_lbl  # type: ignore[attr-defined]
        dlg._name_v = name_v  # type: ignore[attr-defined]
        dlg._tier_v = tier_v  # type: ignore[attr-defined]
        dlg._prov_v = prov_v  # type: ignore[attr-defined]
        dlg._url_v = url_v  # type: ignore[attr-defined]
        dlg._mdl_v = mdl_v  # type: ignore[attr-defined]
        dlg._key_v = key_v  # type: ignore[attr-defined]
        dlg._apply_fn = _apply  # type: ignore[attr-defined]
        dlg._chat_link_lbl = chat_link_lbl  # type: ignore[attr-defined]
        dlg._chat_url_holder = chat_url_holder  # type: ignore[attr-defined]
        dlg._ctx_cb = ctx_cb  # type: ignore[attr-defined]
        dlg._load_mode_cb = lm_cb  # type: ignore[attr-defined]
        dlg._local_model_picker = picker_frame  # type: ignore[attr-defined]
        _sync_adv_visibility()
        self._show_console_inline_panel(dlg)
        if not is_new:
            _fetch()
        else:
            _sync_model_lock()

    def _choose_lan_running_model_dialog(self, slot_num: int, srv_name: str, configured_model: str, running_models: list[str]) -> str:
        """Ask the user whether to switch a LAN slot to one of the server's currently running model(s)."""
        clean_run = [str(m).strip() for m in (running_models or []) if str(m).strip()]
        if not clean_run:
            return ""
        if len(clean_run) == 1:
            target_m = clean_run[0]
            btn_sw = f"Use '{target_m}'"
            choice = chat_ui.show_centered_dialog(
                self,
                f"LAN Server Running Different Model (LLM {slot_num})",
                (
                    f"LAN server '{srv_name}' is currently running:\n"
                    f"  • {target_m}\n\n"
                    f"Your configured model for LLM {slot_num} is '{configured_model or '(none)'}'.\n"
                    f"To avoid interrupting other users, AI Primer Agent cannot change the model running on a LAN server.\n\n"
                    f"Would you like to switch LLM {slot_num} to use '{target_m}'?"
                ),
                kind="info",
                buttons=(btn_sw, "Keep Current"),
                default_button=btn_sw,
                cancel_value="Keep Current",
            )
            return target_m if choice == btn_sw else ""

        # Multiple models currently running on the LAN server -> show clean centered selector dialog
        chosen_box = [""]
        dlg = tk.Toplevel(self)
        dlg.title(f"Select Running LAN Model (LLM {slot_num})")
        dlg.configure(bg=UI_BG)
        dlg.transient(self)
        dlg.grab_set()
        dlg.resizable(False, False)

        hdr = tk.Frame(dlg, bg=UI_HDR_BG, bd=1, relief="groove", padx=12, pady=8)
        hdr.pack(fill="x", padx=10, pady=(10, 6))
        tk.Label(
            hdr, text=f"LAN Server '{srv_name}' — Currently Running Models",
            bg=UI_HDR_BG, fg="#000000", font=("Segoe UI", 10, "bold"), anchor="w",
        ).pack(fill="x")
        body = tk.Frame(dlg, bg=UI_BG, padx=12, pady=4)
        body.pack(fill="both", expand=True)
        tk.Label(
            body,
            text=(
                f"Your configured model '{configured_model or '(none)'}' is not running on '{srv_name}'.\n"
                f"AI Primer Agent cannot change models on shared LAN servers. Choose a currently running model to use:"
            ),
            bg=UI_BG, fg="#000000", font=("Segoe UI", 9), justify="left", wraplength=480, anchor="w",
        ).pack(fill="x", pady=(0, 8))
        pick_v = tk.StringVar(value=clean_run[0])
        cb = ttk.Combobox(body, textvariable=pick_v, values=clean_run, state="readonly", width=52)
        cb.pack(fill="x", pady=(0, 10))
        btns = tk.Frame(dlg, bg=UI_BG)
        btns.pack(fill="x", padx=12, pady=(0, 10))

        def _ok() -> None:
            chosen_box[0] = pick_v.get().strip()
            dlg.destroy()

        def _cancel() -> None:
            chosen_box[0] = ""
            dlg.destroy()

        tk.Button(btns, text="Use Selected Model", command=_ok, font=("Segoe UI", 9, "bold"), bg=BTN_EN_BG, fg=BTN_EN_FG, relief="raised", bd=1, padx=10, pady=3, cursor="hand2").pack(side="left", padx=(0, 6))
        tk.Button(btns, text="Keep Current", command=_cancel, font=("Segoe UI", 9), bg=BTN_EN_BG, fg=BTN_EN_FG, relief="raised", bd=1, padx=10, pady=3, cursor="hand2").pack(side="right")
        dlg.protocol("WM_DELETE_WINDOW", _cancel)
        dlg.bind("<Escape>", lambda _e: _cancel())
        try:
            chat_ui.center_window_over(dlg, self)
        except Exception:
            dlg.update_idletasks()
        self.wait_window(dlg)
        return chosen_box[0]

    def _maybe_offer_lan_running_model_switch(
        self, slot_num: int, running_models: list[str], *, chooser_fn=None,
    ) -> str:
        """When a LAN LLM server is running different model(s), ask the user once whether to switch to a running model."""
        if self._closing:
            return ""
        clean_run = [str(m).strip() for m in (running_models or []) if str(m).strip()]
        if not clean_run:
            return ""
        snum = int(slot_num)
        slot = next((x for x in (self._llm_slots or []) if int(x.get("slot") or 0) == snum), None)
        if not slot or bk.is_slot_model_changeable(slot)[0]:
            return ""
        cur_mdl = str(slot.get("model") or "").strip()
        if any(bk._model_id_matches(m, cur_mdl) for m in clean_run):
            return ""
        seen = getattr(self, "_offered_lan_model_switches", None)
        if not isinstance(seen, set):
            seen = set()
            self._offered_lan_model_switches = seen
        key = (snum, tuple(clean_run))
        if key in seen:
            return ""
        seen.add(key)
        if chooser_fn is None and self._start_hidden:
            return ""
        srv_name = str(slot.get("name") or f"LLM {snum}").strip()
        picker = chooser_fn or self._choose_lan_running_model_dialog
        chosen = str(picker(snum, srv_name, cur_mdl, clean_run) or "").strip()
        if not chosen or not any(bk._model_id_matches(m, chosen) for m in clean_run):
            return ""
        bk.invalidate_slot_inference_cache(snum)
        self._apply_console_llm_change(
            snum,
            srv_name,
            str(slot.get("tier") or "LAN"),
            str(slot.get("provider") or "openai"),
            str(slot.get("base_url") or ""),
            chosen,
            allowed_lan_running=clean_run,
        )
        self.activity_var.set(f"Switched LLM {snum} ({srv_name}) to currently running model '{chosen}'.")
        return chosen

    def _maybe_offer_compatible_local_model(self, slot_num: int, err_msg: str) -> bool:
        """If the bundled LocalLLM fails to load a model (too large / OOM / 500 load crash), offer hardware-matched Setup."""
        if self._closing or self._start_hidden:
            return False
        if not self._is_local_llm_slot(int(slot_num)):
            return False
        if str(getattr(self, "_local_llm_toggle_busy", "") or "") in ("starting", "verifying"):
            return False
        cur_col, cur_msg = self._llm_slot_states.get(int(slot_num), ("", ""))
        if cur_col == "green" or any(k in str(cur_msg or "").lower() for k in ("loading", "starting", "warming")):
            return False
        if not bk.is_model_load_memory_error(err_msg):
            return False
        slot = next((x for x in self._llm_slots if int(x.get("slot") or 0) == int(slot_num)), {})
        mdl = str(slot.get("model") or "active model").strip()
        seen = getattr(self, "_offered_oom_models", None)
        if not isinstance(seen, set):
            seen = set()
            self._offered_oom_models = seen
        key = (int(slot_num), mdl.lower())
        if key in seen:
            return True
        seen.add(key)
        clean_err = re.sub(r"\s+", " ", str(err_msg or "")).strip()[:220]
        choice = chat_ui.show_centered_dialog(
            self,
            "LocalLLM Model Could Not Load",
            (
                f"The selected LocalLLM model ('{mdl}') failed to load on this PC's hardware "
                f"(it may require more GPU VRAM or RAM than currently available).\n\n"
                f"Details: {clean_err}\n\n"
                f"Would you like to open LLM Setup to select or download a hardware-compatible model?"
            ),
            kind="warning",
            buttons=("Choose a Compatible Model...", "Close"),
            default_button="Choose a Compatible Model...",
            cancel_value="Close",
        )
        if choice == "Choose a Compatible Model...":
            self._change_console_llm_slot(int(slot_num))
        return True




    def _trigger_post_error_health_and_diagnosis(
        self, err_text: str, failed_slot: int | None = None,
    ) -> None:
        """After a Console error: deep-probe failing LLM + check all LLMs, log sanitized snapshot, and auto-diagnose."""
        if self._diag_in_flight:
            return
        if self._start_hidden and self._log_dir is None:
            return
        self._diag_in_flight = True
        self.activity_var.set("Running post-error LLM health check & auto-diagnosis...")
        slots = [dict(s) for s in self._llm_slots]
        web_on = bool(self.web_var.get())
        agent_name = self.agent_var.get()
        topic_name = self.topic_var.get()
        log_dir = self._log_dir
        diag_caller = self._diag_caller

        def worker():
            try:
                probed: dict[int, tuple[str, str]] = {}
                for s in slots:
                    snum = int(s["slot"])
                    probed[snum] = bk.probe_llm_slot(
                        s, web_search_on=web_on, deep_check=(snum == failed_slot),
                    )
                self._q.put(("llm_slots_probe", probed))
                health_summary = {str(k): {"rag": v[0], "detail": v[1]} for k, v in probed.items()}
                bk.log_event(
                    "llm", "error_health_check",
                    status="warn" if any(v[0] == "red" for v in probed.values()) else "ok",
                    details={"failed_slot": failed_slot, "slots": health_summary},
                    log_dir=log_dir,
                )
                any_online = any(v[0] in ("green", "amber") for v in probed.values())
                parts = []
                for s in sorted(slots, key=lambda x: int(x["slot"])):
                    sn = int(s["slot"])
                    rc, rm = probed.get(sn, ("gray", "Not tested"))
                    parts.append(f"LLM {sn}: {rc.upper()}" + (f" ({rm[:65]})" if rc != "green" else ""))
                hc_line = " | ".join(parts) + (" — running Auto-Diagnosis..." if any_online else " — no online LLM available.")
                self._q.put(("diag_health", (failed_slot, probed, hc_line)))
                if not any_online:
                    res = {
                        "ok": False, "slot": None, "name": "", "model": "", "tier": "",
                        "diagnosis": "", "reason": "All configured LLMs failed health check; no LLM is online to diagnose this error.",
                    }
                else:
                    ctx = {
                        "failed_slot": failed_slot, "agent": agent_name,
                        "topic": topic_name, "health": health_summary,
                    }
                    res = bk.diagnose_error_with_available_llms(
                        err_text, failed_slot, slots, probed,
                        context_info=ctx, llm_caller=diag_caller,
                    )
                bk.log_event(
                    "llm", "error_diagnosis",
                    status="ok" if res.get("ok") else "warn",
                    details={
                        "failed_slot": failed_slot,
                        "diag_slot": res.get("slot"),
                        "diag_model": res.get("model"),
                        "reason": res.get("reason"),
                        "summary": (res.get("diagnosis") or "")[:320],
                    },
                    log_dir=log_dir,
                )
                self._q.put(("auto_diag", res))
            except Exception as ex:
                bk.log_error("auto_diag_worker", ex, log_dir=log_dir)
            finally:
                self._diag_in_flight = False

        threading.Thread(target=worker, daemon=True).start()

    def _poll_llm_health(self) -> None:
        """Periodic 30-second silent background check of all visible LLM servers (zero flicker, non-blocking)."""
        self._llm_health_poll_job = None
        if getattr(self, "_closing", False):
            return
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        should_probe = (
            (not self._start_hidden)
            and (not self._llm_probe_in_flight)
            and (not getattr(self, "_local_llm_toggle_busy", ""))
            and (not getattr(self, "_chat_busy", False))
        )
        if should_probe:
            try:
                if str(self.state()) == "iconic":
                    should_probe = False
            except tk.TclError:
                pass
        if should_probe:
            self._probe_all_llm_slots(force=False, scan_lan=False, periodic=True)
        try:
            self._llm_health_poll_job = self.after(self.LLM_HEALTH_POLL_MS, self._poll_llm_health)
        except tk.TclError:
            pass

    def _probe_all_llm_slots(self, force: bool = False, scan_lan: bool = False, periodic: bool = False) -> None:
        if self._llm_probe_in_flight:
            if force:
                self._llm_probe_pending = True
            return
        self._llm_probe_in_flight = True
        self._llm_probe_pending = False
        gen = self._llm_probe_gen
        hidden_set = set(getattr(self, "_console_hidden_llm_slots", set()) or set())
        slots = [
            dict(s) for s in self._llm_slots
            if (not periodic) or (int(s["slot"]) not in hidden_set)
        ]
        prev_snap = dict(self._llm_slot_states)
        web_on = bool(self.web_var.get())

        def worker():
            res = {}
            models_by_slot: dict[int, list[str]] = {}
            lan_running_by_slot: dict[int, list[str]] = {}
            try:
                for s in slots:
                    snum = int(s["slot"])
                    res[snum] = bk.probe_llm_slot(s, web_search_on=web_on)
                    try:
                        bk.resolve_llm_chat_url(s, probe_webui=True)
                    except Exception:
                        pass
                    if (not bk.is_slot_model_changeable(s)[0]) and res[snum][0] == "amber" and "lan running:" in (res[snum][1] or "").lower():
                        try:
                            rm_lan = bk.get_running_models_on_server(s, timeout=2.0)
                            if rm_lan.get("running"):
                                lan_running_by_slot[snum] = list(rm_lan["running"])
                        except Exception:
                            pass
                    was_green = (prev_snap.get(snum, ("", ""))[0] == "green")
                    if res[snum][0] != "red" and s.get("enabled", 1) and ((not periodic) or (not was_green)):
                        try:
                            m_list = bk.fetch_slot_models(s)
                            if m_list:
                                models_by_slot[snum] = m_list
                        except Exception:
                            pass
            finally:
                for snum, m_list in models_by_slot.items():
                    self._q.put(("llm_models", (snum, m_list, "", True)))
                self._q.put(("llm_slots_probe", (gen, res, lan_running_by_slot)))

        threading.Thread(target=worker, daemon=True).start()
        if scan_lan and not self._start_hidden:
            self._scan_llm_servers_now(silent=True)

















    def _is_default_topic_dir(self, path_str: str) -> bool:
        norm = str(Path(path_str)).lower().rstrip("\\/") if path_str else ""
        return any(str(Path(v["dir"])).lower().rstrip("\\/") == norm for v in bk.PLATFORMS.values())

    def _reset_console_transcript(self, status_msg: str = "Idle - Project ready") -> None:
        self._conv_id = None
        self._synced_stamp = ""
        self._native_opened = False
        self._llm_switched = False
        self._chat_turns.clear()
        self._trace.clear()
        self.chat_out.configure(state="normal")
        self.chat_out.delete("1.0", "end")
        self.chat_out.configure(state="disabled")
        self.activity_var.set(status_msg)
        if hasattr(self, "stop_btn"):
            self._sync_cancel_clear_btn()

    def _on_topic_change(self, reset_dir: bool = True) -> None:
        platform = self.platform_var.get()
        cur_dir = self.topic_dir_var.get().strip()
        has_proj_md = bool(cur_dir) and (Path(cur_dir) / bk.PROJECT_MD_NAME).is_file()
        if reset_dir:
            if not has_proj_md or self._is_default_topic_dir(cur_dir):
                self.topic_dir_var.set(bk.PLATFORMS[platform]["dir"])
                self._project_name = Path(bk.PLATFORMS[platform]["dir"]).name
                self._extra_folders.clear()
                self._conv_id = None
                self._synced_stamp = ""
                self._native_opened = False
                self._chat_turns.clear()
                self._llm_switched = False
            else:
                self._sync_active_project_md()
        if platform == "WordPress & Websites":
            self.wp_bar.pack(fill="x", pady=(4, 0))
            if not self._top_panels_hidden and str(self.console_top_panel) in self._pane_names():
                self.console_paned.paneconfigure(self.console_top_panel, height=self._top_panel_max_h())
        else:
            self.wp_bar.pack_forget()
            if not self._top_panels_hidden and str(self.console_top_panel) in self._pane_names():
                self.console_paned.paneconfigure(self.console_top_panel, height=self._top_panel_max_h())
        self.console_platform_var.set(platform)
        self._refresh_context_strip()
        if self._updates:
            self._apply_updates(self._updates, verbose=False)

    def _collect_project_target_records(self) -> list[dict]:
        """Collect non-secret target descriptors for Project.md."""
        return [entry for _key, entry, _is_conn in self._collect_console_targets()]

    def _on_input_change(self, _e=None) -> None:
        """Enable Send only when text is non-empty and mark active Task dirty as soon as user types."""
        if self._task_dir:
            cur_draft = self.chat_in.get("1.0", "end-1c")
            if cur_draft != self._saved_draft_text:
                self.mark_task_dirty()
        self._update_send_state(set_activity=False)

    def _sync_active_project_md(self, cline_session_id: str | None = None) -> None:
        pdir = self.topic_dir_var.get().strip()
        if not pdir or not (Path(pdir) / bk.PROJECT_MD_NAME).is_file():
            return
        db_targets: list[dict] = []
        desc = ""
        pid = self._active_project_db_id()
        if pid is not None and (not self._start_hidden or self._db_path is not None):
            try:
                prec = bk.get_project_db(pid, db_path=self._db_path)
                if prec:
                    desc = str(prec.get("description") or "")
                db_targets = bk.list_project_targets_db(pid, include_ancestors=False, include_children=True, db_path=self._db_path)
            except Exception:
                pass
        eff_sid = cline_session_id if cline_session_id is not None else (self._conv_id or None)
        bk.sync_project_md(
            pdir,
            self.topic_var.get(),
            extra_folders=self._extra_folders,
            targets=self._collect_project_target_records(),
            web_server=self.web_srv_var.get().strip(),
            database=self.db_var.get().strip(),
            project_name=self._project_name,
            description=desc or None,
            llm_slots=self._llm_slots,
            db_targets=db_targets or None,
            cline_session_id=eff_sid,
        )
        if not self._start_hidden or self._db_path is not None:
            try:
                bk.upsert_project_db(pdir, self._project_name, platform=self.platform_var.get(), db_path=self._db_path)
            except Exception:
                pass
        if self._task_dir:
            self.mark_task_dirty()

    def close_active_project(self) -> bool:
        """Cleanly close the active Project (persisting Project.md & session) and leave Console chatting to active LLM."""
        if self._chat_proc and self._chat_proc.poll() is None:
            return False
        pdir = self.topic_dir_var.get().strip()
        if not pdir:
            return False
        if not self._start_hidden and not self._confirm_discard_dirty_task("closing the active Project"):
            return False
        # Save latest Project.md descriptors, checksummed artifact bundle & Cline session ID
        try:
            self._sync_active_project_md()
            bk.export_project_bundle(pdir, db_path=self._db_path)
        except Exception:
            pass
        if hasattr(self, "cline_embed") and self.cline_embed is not None:
            try:
                self.cline_embed.stop()
            except Exception:
                pass
        try:
            self._snapshot_active_task_cline_session()
        except Exception:
            pass
        self._active_task_record = None
        self._active_task_started_at = ""
        if hasattr(self, "console_task_var"):
            self.console_task_var.set("")
        closed_name = self._project_name or Path(pdir).name or "Project"
        self.topic_dir_var.set("")
        self._project_name = ""
        self._extra_folders = []
        self._task_name = ""
        self._task_dir = ""
        self._task_dirty = False
        self._saved_draft_text = ""
        self._conv_id = None
        self._synced_stamp = ""
        self._native_opened = False
        if not self._start_hidden:
            bk.clear_last_project()
        # Switch Console cleanly into Direct Chat against the active LLM model
        if "Direct Chat" in list(self.agent_cb["values"]):
            self.agent_var.set("Direct Chat")
            self._update_snap_btn_label()
            self._sync_console_view_mode(launch_cline=False)
        self.console_project_var.set("(No Active Project — Direct LLM Chat)")
        self.console_task_var.set("(No Active Task)")
        self._reset_console_transcript(f"Closed Project '{closed_name}' — Console ready for Direct LLM Chat.")
        self._refresh_context_strip()
        self._update_send_state()
        return True

    def clear_console_history(self, sessions_db_override: Path | None = None) -> dict | None:
        """Archive current Cline/Console context history into <Project>\\History\\ & SQLite, then clear active session."""
        if self._chat_proc and self._chat_proc.poll() is None:
            return None
        pdir = self.topic_dir_var.get().strip()
        agent = self.agent_var.get()
        sid = self._conv_id or ""
        if not sid and pdir:
            try:
                sess = bk.get_cline_session(cwd=pdir)
                if sess:
                    sid = str(sess.get("session_id") or "")
            except Exception:
                pass
        res = bk.archive_and_clear_cline_history(
            pdir,
            session_id=sid,
            turns=list(self._chat_turns),
            project_id=self._active_project_db_id(),
            task_id=self._active_task_db_id(),
            agent=agent,
            db_path=self._db_path,
            sessions_db_override=sessions_db_override,
        )
        # If a Task is active, snapshot & archive its current per-Task session so the fresh Cline session starts clean
        act_t = getattr(self, "_active_task_record", None)
        if act_t and (str(act_t.get("task_dir") or "").strip() or act_t.get("id") is not None):
            try:
                self._snapshot_active_task_cline_session()
                if str(act_t.get("task_dir") or "").strip():
                    bk.archive_task_cline_session(str(act_t["task_dir"]))
                bk.clear_task_cline_session_blob_db(
                    task_id=act_t.get("id"), task_dir=str(act_t.get("task_dir") or ""), db_path=self._db_path,
                )
                act_t["cline_session_id"] = ""
                self._active_task_started_at = time.strftime("%Y-%m-%dT%H:%M:%S")
                self._last_task_session_snap_stamp = ""
            except Exception:
                pass
        self._conv_id = None
        self._synced_stamp = ""
        self._native_opened = False
        self._chat_turns.clear()
        self._current_plan_hash = ""
        self._sync_verify_plan_btn()
        self.save_cline_session_prefs()
        if pdir and (Path(pdir) / bk.PROJECT_MD_NAME).is_file():
            try:
                self._sync_active_project_md(cline_session_id="")
            except Exception:
                pass
        self._reset_console_transcript(f"Cline cleared (archived {res.get('turn_count', 0)} turn(s)).")
        if agent == "Cline" and hasattr(self, "cline_embed") and not self._start_hidden:
            self.cline_embed.start(pdir or str(IDE_ROOT), None, force_restart=True)
        self._refresh_context_strip()
        self.activity_var.set(f"Cline cleared (archived -> {Path(res['archive_md_path']).name}).")
        return res

    def create_project_in_dir(
        self,
        project_dir: str,
        platform: str,
        extra_folders: list[str] | None = None,
        include_targets: bool = True,
        web_server: str = "",
        database: str = "",
        project_name: str = "",
        parent_project_id: int | None = None,
        description: str = "",
        extra_platforms: list[str] | None = None,
        extra_ignores: list[str] | None = None,
        move_reference_docs: bool = False,
    ) -> dict:
        """Create/initialize a Project folder, provision default Cross-OS + platform connectors, register in SQLite & switch Console."""
        t = platform if platform in bk.PLATFORMS else "IT Services"
        extras = [str(p).strip() for p in (extra_platforms or []) if str(p).strip() in bk.PLATFORMS and str(p).strip() != t]
        ws = web_server or self.web_srv_var.get().strip()
        db = database or self.db_var.get().strip()
        targets = self._collect_project_target_records() if include_targets else []
        info = bk.create_project(
            project_dir, t,
            extra_folders=extra_folders or [],
            targets=targets,
            web_server=ws, database=db,
            project_name=project_name,
            description=description,
            llm_slots=self._llm_slots,
            extra_platforms=extras,
            extra_ignores=extra_ignores,
            move_reference_docs=move_reference_docs,
        )
        self.platform_var.set(t)
        self._extra_platforms = list(extras)
        if ws:
            self.web_srv_var.set(ws)
        if db:
            self.db_var.set(db)
        self.topic_dir_var.set(info["project_dir"])
        self._project_name = info["name"]
        self._task_name = ""
        self._task_dir = ""
        self._task_dirty = False
        self._saved_draft_text = ""
        self._extra_folders = list(info["extra_folders"])
        try:
            bk.supplement_project_connectors(
                info["project_dir"], [t] + extras, targets,
                portable_root=IDE_ROOT, enable_mcps=(not self._start_hidden),
            )
        except Exception:
            pass
        self._reset_console_transcript(f"Project ready: {info['name']} ({t})")
        self._on_topic_change(reset_dir=False)
        if not self._start_hidden or self._db_path is not None:
            try:
                bk.mark_project_closed(info["project_dir"], False, db_path=self._db_path)
                prec = bk.sync_project_db(info["project_dir"], db_path=self._db_path)
                if prec:
                    cfg = {
                        "platform": t,
                        "llm_models": [f"{s.get('provider')}/{s.get('model')}" for s in self._llm_slots if s.get("enabled", 1) and s.get("model")],
                        "target_computers": [tg.get("alias") or tg.get("host") for tg in targets],
                        "target_folders": list(info.get("folders") or [info["project_dir"]]),
                    }
                    upd: dict = {"config_json": cfg}
                    if parent_project_id is not None:
                        upd["parent_project_id"] = int(parent_project_id)
                    bk.update_project_db(int(prec["id"]), upd, db_path=self._db_path)
                self._refresh_projects_tree(sync_disk=False)
            except Exception:
                pass
        self._refresh_console_project_task_selectors()
        self._record_dev_event("Console", "new_project_btn", "create_project", {"platform": t, "parent_project_id": parent_project_id}, {"project_name": info["name"]})
        if not self._start_hidden:
            bk.save_last_project(info["project_dir"])
        return info

    def open_project_dir(self, project_dir: str, prompt_init: bool = True, *, exact_dir: bool = False) -> dict | None:
        """Open a Project root folder containing Project.md (resolving subfolders up to Project.md unless exact_dir=True)."""
        if self._chat_proc and self._chat_proc.poll() is None:
            return None
        if not exact_dir:
            res_root = bk.resolve_project_root(project_dir)
            if res_root.get("found"):
                project_dir = str(res_root["root"])
        if not self._start_hidden and project_dir and Path(project_dir).is_dir():
            try:
                os.chdir(str(Path(project_dir).resolve()))
            except OSError:
                pass
        info = bk.load_project(project_dir)
        if not info["exists"]:
            if prompt_init:
                self.open_or_init_project_folder(project_dir)
                return None
            self.topic_dir_var.set(str(Path(project_dir)))
            self._project_name = Path(project_dir).name or "Project"
            self._task_name = ""
            self._task_dir = ""
            self._task_dirty = False
            self._extra_folders.clear()
            self._reset_console_transcript(f"Opened folder: {project_dir}")
            self._on_topic_change(reset_dir=False)
            return info

        norm_pf = bk.normalize_project_type(info.get("platform"))
        if norm_pf in bk.PLATFORMS:
            self.platform_var.set(norm_pf)
        if info["web_server"]:
            self.web_srv_var.set(info["web_server"])
        if info["database"]:
            self.db_var.set(info["database"])
        try:
            self._snapshot_active_task_cline_session()
        except Exception:
            pass
        self._active_task_record = None
        self._active_task_started_at = ""
        if hasattr(self, "console_task_var"):
            self.console_task_var.set("")
        self.topic_dir_var.set(info["project_dir"])
        self._project_name = info["name"]
        self._task_name = ""
        self._task_dir = ""
        self._task_dirty = False
        self._extra_folders = list(info["extra_folders"])
        self._apply_project_targets(info["targets"])
        try:
            bk.supplement_project_connectors(
                info["project_dir"], [self.platform_var.get()] + list(getattr(self, "_extra_platforms", []) or []),
                info["targets"], portable_root=IDE_ROOT, enable_mcps=(not self._start_hidden),
            )
        except Exception:
            pass
        self._reset_console_transcript(f"Opened Project: {info['name']} ({self.topic_var.get()})")
        self._on_topic_change(reset_dir=False)
        # Automatically restore Cline chat / context history from Project.md or Cline sessions.db
        saved_sid = str(info.get("cline_session_id") or "").strip()
        sess = bk.get_cline_session(session_id=saved_sid or None, cwd=info["project_dir"])
        if sess:
            self._conv_id = str(sess.get("session_id") or saved_sid)
            turns = bk.read_session_turns(str(sess.get("messages_path") or ""))
            if turns:
                self._chat_turns = list(turns)
                self._synced_stamp = f"{self._conv_id}|{sess.get('updated_at', '')}"
                self._render_turns_to_console(self._chat_turns)
                self.activity_var.set(f"Restored Cline history ({len(turns)} message(s)) for '{info['name']}'.")
        elif saved_sid:
            self._conv_id = saved_sid
        self._sync_cline_session(auto=False)
        if self._ui_ready and self.agent_var.get() == "Cline" and hasattr(self, "cline_embed") and not self._start_hidden:
            if getattr(self, "_cline_gate_frame", None) is not None:
                self.show_console_setup_form()
            else:
                self._preflight_trim_cline_session(info["project_dir"], self._conv_id)
                self.cline_embed.start(info["project_dir"], self._conv_id, force_restart=True)
                self._schedule_local_kv_prewarm(delay_ms=1600, work_dir=info["project_dir"], conv_id=self._conv_id)
        if not self._start_hidden or self._db_path is not None:
            try:
                bk.mark_project_closed(info["project_dir"], False, db_path=self._db_path)
                bk.sync_project_db(info["project_dir"], db_path=self._db_path)
                self._refresh_projects_tree(sync_disk=False)
            except Exception:
                pass
        self._refresh_console_project_task_selectors()
        if not self._start_hidden:
            bk.save_last_project(info["project_dir"])
        return info

    def _apply_project_targets(self, proj_targets: list[dict]) -> None:
        """Pre-fill non-secret target slots from Project.md without clobbering active sessions."""
        if not proj_targets:
            return
        active_by_slot = {int(t.get("slot", 0)): t for t in bk.load_targets()}
        for t in proj_targets:
            slot = int(t.get("slot", 0) or 0)
            if not (1 <= slot <= len(self._slots)) or slot in active_by_slot:
                continue
            sf = self._slots[slot - 1]
            sf.load_entry(t)
            if t.get("protocol") != "local":
                sf.status_var.set("Loaded from Project.md (Not Logged In)")

    def _show_console_inline_panel(self, panel: tk.Widget) -> None:
        """Mount an inline form inside the Console parent panel (zero floating Toplevel)."""
        if self._console_active_inline is not None:
            try:
                self._console_active_inline.destroy()
            except Exception:
                pass
        for child in list(self._console_inline_host.winfo_children()):
            child.pack_forget()
        if hasattr(self, "cline_embed") and self.cline_embed is not None:
            try:
                self.cline_embed.set_visible(False)
            except Exception:
                pass
        if hasattr(self, "workspace_embed") and self.workspace_embed is not None:
            try:
                self.workspace_embed.set_visible(False)
            except Exception:
                pass
        self.console_paned.pack_forget()
        self._console_inline_host.pack(fill="both", expand=True)
        panel.pack(fill="both", expand=True)
        self._console_active_inline = panel

    def _close_console_inline_panel(self) -> None:
        """Close the active inline Console panel and restore the Console workspace."""
        if self._console_active_inline is not None:
            try:
                self._console_active_inline.destroy()
            except Exception:
                pass
        for child in list(self._console_inline_host.winfo_children()):
            child.pack_forget()
        self._console_active_inline = None
        self._console_inline_host.pack_forget()
        self.console_paned.pack(fill="both", expand=True)
        self._sync_split_overlays()
        self._sync_active_skills_and_targets(sync_workspace=not self._start_hidden)




    def open_playbook_form(self, entity_type: str = "task", host: str = "console") -> None:
        """Open inline Guided Playbook Builder inside its parent panel (Console or Projects)."""
        use_pm = (host == "pm") and hasattr(self, "_pm_inline_host")
        parent_host = self._pm_inline_host if use_pm else self._console_inline_host
        close_fn = self._close_pm_inline_panel if use_pm else self._close_console_inline_panel
        pf = self.platform_var.get() if self.platform_var.get() in bk.PLATFORMS else "IT Services"
        pid = self._active_project_db_id()
        prebound = bk.list_project_targets(pid, db_path=self._db_path) if pid is not None else []
        panel = pb_ui.InlinePlaybookPanel(
            parent_host, self, entity_type=entity_type, platform=pf,
            on_submit=lambda comp, send: self._on_playbook_submitted(comp, send, close_fn),
            on_cancel=close_fn,
        )
        panel.configure_context(
            entity_type=entity_type, platform=pf,
            extra_platforms=list(getattr(self, "_extra_platforms", []) or []),
            prebound_targets=prebound[:6],
            lock_project_type=(entity_type != "project" and pid is not None),
        )
        if use_pm:
            self._show_pm_inline_panel(panel)
        else:
            self._show_console_inline_panel(panel)

    def _sync_active_skills_and_targets(self, *, sync_workspace: bool = False) -> list[dict]:
        """Resolve optimal Agent Skills (Base Cross-OS + Platform(s) + Services) and sync workspace .cline/skills."""
        pf = self.platform_var.get()
        extras = list(getattr(self, "_extra_platforms", []) or [])
        pid = self._active_project_db_id()
        try:
            canon = bk.list_project_targets(pid, db_path=self._db_path) if pid is not None else bk.list_targets(active_only=True, db_path=self._db_path)
        except Exception:
            canon = []
        skills = bk.resolve_skills_for_context(pf, canon, extra_platforms=extras)
        self._active_skills = skills
        names = [s["name"] for s in skills if s.get("name")]
        if hasattr(self, "active_skills_var"):
            pf_lbl = pf + (f" + {', '.join(extras)}" if extras else "")
            self.active_skills_var.set(f"Active Skills ({pf_lbl}): " + (", ".join(f"/{n}" for n in names) if names else "(none)"))
        if sync_workspace and names:
            wdir = self.topic_dir_var.get().strip()
            if wdir and Path(wdir).is_dir():
                try:
                    bk.supplement_project_connectors(
                        wdir, [pf] + extras, canon,
                        portable_root=IDE_ROOT, enable_mcps=(not self._start_hidden),
                    )
                except Exception:
                    pass
        return skills

    def _on_playbook_submitted(self, compiled: dict, send_to_console: bool, close_fn) -> None:
        """Persist Playbook output for Project/Task/Task Action/Test/Test Action, attach Targets & optionally send."""
        close_fn()
        et = compiled.get("entity_type", "task")
        title = compiled.get("title", "").strip() or "Guided Item"
        pf = compiled.get("platform") or self.platform_var.get() or "IT Services"
        all_plats = [str(p).strip() for p in (compiled.get("platforms") or [pf]) if str(p).strip() in bk.PLATFORMS] or [pf]
        extra_plats = [p for p in all_plats if p != pf]
        if extra_plats:
            cur_ext = list(getattr(self, "_extra_platforms", []) or [])
            for ep in extra_plats:
                if ep not in cur_ext and ep != self.platform_var.get():
                    cur_ext.append(ep)
            self._extra_platforms = cur_ext
        brief = compiled.get("brief_markdown", "")
        tids = [int(x) for x in (compiled.get("target_ids") or [])]
        pid = self._active_project_db_id()

        if pf in bk.PLATFORMS:
            self.platform_var.set(pf)
            if hasattr(self, "console_platform_var"):
                self.console_platform_var.set(pf)

        if et == "project":
            safe_dir = bk.PROJECTS_ROOT / "".join(c if c.isalnum() or c in " -_." else "_" for c in title).strip()
            self.create_project_in_dir(str(safe_dir), pf, project_name=title)
            new_pid = self._active_project_db_id()
            if new_pid is not None:
                bk.update_project_db(new_pid, {"description": brief[:4000]}, db_path=self._db_path)
                if tids:
                    bk.attach_targets_to_entity("project", new_pid, tids, enforce_parent_project_scope=False, db_path=self._db_path)
        elif et == "task":
            self.new_task(title)
            tid = self._active_task_db_id()
            sel_sk = list(compiled.get("selected_skills") or [])
            sel_tl = list(compiled.get("selected_tools") or [])
            if tid is not None:
                ov_cfg = json.dumps({"selected_skills": sel_sk, "selected_tools": sel_tl}, ensure_ascii=False)
                bk.update_task_db(
                    tid,
                    {
                        "description": (compiled.get("description") or brief)[:4000],
                        "comments": str(compiled.get("comments") or "")[:2000],
                        "item_type": str(compiled.get("item_type") or "Task"),
                        "priority": str(compiled.get("priority") or "Medium"),
                        "status": str(compiled.get("status") or "Open"),
                        "app_area": str(compiled.get("app_area") or ""),
                        "ui_element": str(compiled.get("ui_element") or ""),
                        "schedule_type": str(compiled.get("schedule_type") or "one_off"),
                        "schedule_cadence": str(compiled.get("schedule_cadence") or ""),
                        "schedule_time": str(compiled.get("schedule_time") or ""),
                        "config_override_json": ov_cfg,
                    },
                    db_path=self._db_path,
                )
                if pid is not None and tids:
                    for xid in tids:
                        bk.attach_target_to_project(pid, xid, db_path=self._db_path)
                    bk.attach_targets_to_entity("task", tid, tids, db_path=self._db_path)
            wdir_t = self.topic_dir_var.get().strip()
            if wdir_t and Path(wdir_t).is_dir() and sel_sk:
                try:
                    bk.sync_workspace_skills(wdir_t, [{"name": s} for s in sel_sk], portable_root=IDE_ROOT)
                except Exception:
                    pass
        elif et == "task_action":
            tid = self._active_task_db_id()
            if tid is None:
                self.new_task(title)
                tid = self._active_task_db_id()
            if tid is not None:
                act = bk.record_task_action(
                    tid, title=title, action_type="llm_prompt", description=brief[:4000],
                    agent=self.agent_var.get(), command_issued=brief[:4000],
                    payload_json=compiled.get("payload_json", "{}"), db_path=self._db_path,
                )
                aid = act.get("action_id") or act.get("id")
                if aid and pid is not None and tids:
                    for xid in tids:
                        bk.attach_target_to_project(pid, xid, db_path=self._db_path)
                    try:
                        bk.attach_targets_to_entity("task_action", int(aid), tids, db_path=self._db_path)
                    except Exception:
                        pass
        elif et == "test_case":
            code = "TC-PB-" + "".join(c for c in title.upper() if c.isalnum())[:10]
            tc = bk.upsert_test_case_db(
                code=code, title=title, level=(compiled.get("values", {}).get("test_level") or "integration").lower(),
                scope_type="project" if pid else "global", project_id=pid, task_id=self._active_task_db_id(),
                safety_mode=compiled.get("safety_mode") or "readonly",
                steps=[{"title": title, "action_type": "verification", "command_hint": brief[:2000]}],
                expected={"criteria": compiled.get("values", {}).get("expected", "")},
                db_path=self._db_path,
            )
            if tc.get("id") and pid is not None and tids:
                for xid in tids:
                    bk.attach_target_to_project(pid, xid, db_path=self._db_path)
                bk.attach_targets_to_entity("test_case", int(tc["id"]), tids, db_path=self._db_path)
        elif et == "test_action":
            tcs = bk.list_test_cases_db(project_id=pid, db_path=self._db_path) if pid else bk.list_test_cases_db(db_path=self._db_path)
            tc_id = int(tcs[0]["id"]) if tcs else None
            if tc_id is None:
                tc = bk.upsert_test_case_db(
                    code="TC-PB-AUTO", title=f"{title} Suite", project_id=pid,
                    safety_mode=compiled.get("safety_mode") or "readonly", db_path=self._db_path,
                )
                tc_id = int(tc["id"])
            ta = bk.upsert_test_action(
                tc_id, title=title, action_type="verification",
                safety_mode=compiled.get("safety_mode") or "readonly",
                command_or_input={"brief": brief[:2000]},
                expected={"criteria": compiled.get("values", {}).get("expected", "")},
                db_path=self._db_path,
            )
            if ta.get("id") and pid is not None and tids:
                for xid in tids:
                    bk.attach_target_to_project(pid, xid, db_path=self._db_path)
                bk.attach_targets_to_entity("test_action", int(ta["id"]), tids, db_path=self._db_path)

        wdir_active = self.topic_dir_var.get().strip()
        if wdir_active and Path(wdir_active).is_dir():
            try:
                base_pf = self.platform_var.get() or pf
                merged_plats = [base_pf] + [p for p in (list(getattr(self, "_extra_platforms", []) or []) + all_plats) if p != base_pf]
                bk.supplement_project_connectors(
                    wdir_active, merged_plats,
                    portable_root=IDE_ROOT, enable_mcps=(not self._start_hidden),
                )
            except Exception:
                pass
        self._sync_active_skills_and_targets(sync_workspace=not self._start_hidden)
        self._refresh_projects_tree(sync_disk=False)
        self._refresh_context_strip()
        self.activity_var.set(f"Saved Task Template ({bk.ENTITY_LABELS.get(et, et)}): {title}")
        if send_to_console:
            self._set_chat_in_text(brief)
            self._on_input_change()
            if hasattr(self, "cline_embed") and self.cline_embed is not None and self.agent_var.get() == "Cline":
                try:
                    self.clipboard_clear()
                    self.clipboard_append(brief)
                    self.activity_var.set("Playbook saved & copied to clipboard (ready to paste into Embedded Cline or Direct Chat).")
                except Exception:
                    pass

    def _attach_project_wizard_targets(
        self,
        res: dict,
        pname: str,
        *,
        add_active_folders: bool = False,
    ) -> None:
        """Persist Project target computer, site URL, and extra folders from wizard/create form cleanly."""
        try:
            pdir = str(Path(res["project_dir"]).resolve())
            prow = bk.upsert_project_db(
                pdir, pname, res["platform"],
                description=res.get("description", ""), db_path=self._db_path,
            )
            pid = int(prow["id"])
            tspec = res.get("target_spec") or {}
            tmode = tspec.get("mode", "local")
            comp_id: int | None = None
            if tmode == "existing" and tspec.get("existing_target_id"):
                comp_id = int(tspec["existing_target_id"])
            elif tmode == "remote" and tspec.get("host"):
                comp = bk.upsert_target_db(
                    "computer", tspec.get("alias") or tspec["host"], host=tspec["host"],
                    protocol=tspec.get("protocol", "ssh-dpapi"),
                    port=(int(tspec["port"]) if tspec.get("port") else None),
                    os_type=tspec.get("os_type", "Linux"), db_path=self._db_path,
                )
                comp_id = int(comp["id"])
            else:
                loc = bk.upsert_target_db(
                    "computer", "localhost", short_name="localhost", host="127.0.0.1",
                    protocol="local", port=None, os_type=bk.detect_host_os_label(), db_path=self._db_path,
                )
                comp_id = int(loc["id"])
            if comp_id:
                bk.attach_target_to_project_db(pid, comp_id, is_default=True, db_path=self._db_path)
                if tspec.get("url"):
                    svc = bk.upsert_child_service_db(
                        comp_id, f"{pname} Site", target_type="url",
                        protocol=("https" if str(tspec["url"]).lower().startswith("https") else "http"),
                        port=(int(tspec["port"]) if tspec.get("port") else None),
                        service_app=tspec.get("service_app", ""), uri_or_path=tspec["url"], db_path=self._db_path,
                    )
                    bk.attach_target_to_project_db(pid, int(svc["id"]), role="service", db_path=self._db_path)
                for ef in (res.get("extra_folders") or []):
                    if add_active_folders:
                        self.add_active_folder(ef)
                    fld = bk.upsert_child_folder_db(comp_id, ef, db_path=self._db_path)
                    bk.attach_target_to_project_db(pid, int(fld["id"]), role="folder", db_path=self._db_path)
            bk.export_project_bundle(pdir, db_path=self._db_path)
        except Exception:
            pass

    def _build_standalone_exe_for_project(self, proj_info: dict) -> None:
        """Build a stripped standalone Child .exe for the active project in a background thread."""
        pdir = str(proj_info.get("folder") or self.topic_dir_var.get() or "").strip()
        pname = str(proj_info.get("name") or Path(pdir).name or "Standalone_App").strip()
        prof_path = Path(pdir) / "app_profile.json"
        if not pdir or not prof_path.is_file():
            if hasattr(self, "activity_var"):
                self.activity_var.set("Save Project Details with 'Standalone Application' checked first to generate app_profile.json.")
            return
        if hasattr(self, "activity_var"):
            self.activity_var.set(f"Building Standalone .exe for '{pname}' in background...")
        if self._start_hidden:
            self._last_standalone_build_req = {"profile_path": str(prof_path), "output_dir": pdir, "name": pname}
            return

        def _bg() -> None:
            res = bk.build_child_exe_from_profile(prof_path, output_dir=pdir, app_root=IDE_ROOT)
            msg = f"Standalone .exe built in {pdir}." if res.get("ok") else f"Standalone .exe build failed: {res.get('error') or res.get('stderr', '')[:160]}"
            self.after(0, lambda m=msg: self.activity_var.set(m) if hasattr(self, "activity_var") else None)

        threading.Thread(target=_bg, daemon=True, name="build-standalone-exe").start()

    def _new_project_dialog(self, initial_dir: str = "", *, initial_parent_id: int | None = None) -> wiz_ui.InlineNewProjectForm | None:
        """Open the streamlined 1-screen New Project / Standalone Application inline onboarding panel."""
        if self._chat_proc and self._chat_proc.poll() is None:
            return None
        if not self._confirm_discard_dirty_task("creating a new Project"):
            return None
        custom_pts = bk.get_custom_project_types_db(db_path=self._db_path) if (not self._start_hidden or self._db_path is not None) else []
        all_pts = bk.list_project_types(custom_pts)
        parent_projs = bk.query_projects_db(db_path=self._db_path) if (not self._start_hidden or self._db_path is not None) else []
        close_fn = self._close_console_inline_panel
        panel = wiz_ui.InlineNewProjectForm(
            self._console_inline_host,
            initial_dir=initial_dir,
            project_types=all_pts,
            parent_projects=parent_projs,
            initial_parent_id=initial_parent_id,
            on_confirm=lambda r: self._finalize_new_project_form(r, close_fn),
            on_open_existing=lambda d: (close_fn(), self.open_project_dir(d, prompt_init=False)),
            on_cancel=close_fn,
        )
        self._show_console_inline_panel(panel)
        return panel

    def _finalize_new_project_form(self, res: dict, close_fn) -> dict:
        """Create/register a new Portfolio Project or Standalone App, pre-fill Project Details, and hand off to Cline in Plan mode."""
        close_fn()
        pdir = str(Path(res["project_dir"]))
        pname = str(res.get("name") or Path(pdir).name).strip()
        ptype = str(res.get("project_type") or "Software Application").strip()
        is_sa = bool(res.get("is_standalone_app", False))
        is_custom = bool(res.get("is_custom_type", False))
        summary = str(res.get("summary") or "").strip()
        scan = dict(res.get("scan") or bk.inspect_folder_for_project_details(pdir, ptype, summary=summary, is_standalone_app=is_sa))

        Path(pdir).mkdir(parents=True, exist_ok=True)
        if is_custom:
            try:
                bk.add_custom_project_type_db(ptype, db_path=self._db_path)
            except Exception:
                pass

        # Scaffold baseline living files non-destructively (keeps any existing codebase intact)
        self.create_project_in_dir(
            pdir, ptype, project_name=pname, description=summary,
            include_targets=(ptype in ("IT Services", "WordPress & Websites")),
        )
        # Pre-populate Project Details in SQLite from our deterministic folder pre-scan
        rec = bk.upsert_project_db(pdir, pname, ptype, db_path=self._db_path)
        self._active_project_id = int(rec["id"])
        parent_pid = res.get("parent_project_id")
        if parent_pid is not None and not is_sa:
            try:
                bk.set_project_parent_db(int(rec["id"]), int(parent_pid), db_path=self._db_path)
            except Exception:
                pass
        rec_subs = list(res.get("subcategories") or scan.get("recommended_subcategories") or [])
        pref_ide = str(res.get("preferred_ide") or scan.get("preferred_ide") or "Embedded Cline / CLI")
        sel_skills = list(res.get("selected_skills") or [])
        sel_tools = list(res.get("selected_tools") or [])
        sel_mcps = list(res.get("selected_mcps") or [])
        missing_dl = list(res.get("missing_downloads") or [])
        bk.set_project_properties_db(
            pdir, subcategories=rec_subs, scope_description=summary,
            is_standalone_app=is_sa, preferred_ide=pref_ide, db_path=self._db_path,
        )
        import cline as _hcap
        for sk in sel_skills:
            _hcap.save_attached_capability("project", pdir, "Skill", sk, db_path=self._db_path)
        for tl in sel_tools:
            _hcap.save_attached_capability("project", pdir, "Tool", tl, db_path=self._db_path)
        gh_url = str(scan.get("github_repo_url") or "").strip()
        gh_dir = str(scan.get("github_local_dir") or "").strip()
        if gh_url or gh_dir:
            try:
                bk.update_project_db(int(rec["id"]), {"github_repo_url": gh_url, "github_local_dir": gh_dir}, db_path=self._db_path)
            except Exception:
                pass

        # Write app_profile.json (with Git metadata + user-chosen Skills/Tools so Cline updates auto-sync back into Project Details)
        try:
            import workspace as _hcb
            prof = _hcb.build_app_profile(
                pname, ptype, pdir,
                subcategories=rec_subs, scope_description=summary,
                is_standalone_app=is_sa, preferred_ide=pref_ide,
                include_remote_access=(ptype in ("IT Services", "WordPress & Websites") or ("remote-ops" in sel_mcps)),
                include_open_interpreter=("open-interpreter" in sel_mcps or "Open Interpreter" in sel_tools),
            )
            if sel_skills:
                prof["skills"] = sorted(set(list(prof.get("skills") or []) + sel_skills))
            if sel_tools:
                prof["tools"] = sorted(set(list(prof.get("tools") or []) + sel_tools))
            if sel_mcps:
                prof["mcps"] = sorted(set(list(prof.get("mcps") or []) + sel_mcps))
            if gh_url:
                prof["github_repo_url"] = gh_url
                prof["github_local_dir"] = gh_dir
            _hcb.save_app_profile(pdir, prof)
        except Exception:
            pass

        # Auto-install any checked missing portable tools cleanly in the background (non-blocking)
        if bool(res.get("auto_install_missing", True)) and missing_dl and (not self._start_hidden):
            port_ids = [str(m.get("install_id") or "") for m in missing_dl if m.get("install_kind") == "portable" and m.get("install_id")]
            if port_ids:
                def _bg_install_tools(ids=list(port_ids)) -> None:
                    try:
                        import workspace as _hinst
                        by_id = {str(it["id"]): it for it in _hinst.CATALOG}
                        for tid in ids:
                            it = by_id.get(tid)
                            if it:
                                _hinst.install_item(it, "portable", IDE_ROOT, lambda _m: None)
                    except Exception:
                        pass
                threading.Thread(target=_bg_install_tools, daemon=True).start()

        self._sync_active_skills_and_targets(sync_workspace=True)
        prompt = bk.build_new_project_onboarding_prompt(
            pname, ptype, pdir, summary=summary, is_standalone_app=is_sa, scan=scan,
        )
        if sel_tools or missing_dl:
            extra_lines = ["", "### User-Selected Skills, Tools & IDE"]
            extra_lines.append(f"- **Preferred IDE:** {pref_ide}")
            if sel_tools:
                extra_lines.append(f"- **Selected Tools:** {', '.join(sel_tools)}")
            if sel_skills:
                extra_lines.append(f"- **Selected Skills:** {', '.join(sel_skills)}")
            guided = [m for m in missing_dl if m.get("install_kind") != "portable"]
            if guided:
                extra_lines.append("- **Requested Missing Tools (Offer Simple Curated FOSS Install):** " + ", ".join(f"{m['label']} ({m['install_label']})" for m in guided))
            prompt = prompt + "\n" + "\n".join(extra_lines) + "\n"
        out: dict = {"ok": True, "project_dir": pdir, "name": pname, "project_type": ptype, "is_standalone_app": is_sa, "prompt": prompt}
        if bool(res.get("launch_cline", True)):
            self._send_work_item_to_cline({
                "title": f"Onboard Project - {pname}",
                "item_type": "Task",
                "status": "Open",
                "priority": "High",
                "project_folder": pdir,
                "description": prompt,
                "notes": f"Auto-generated by New Project onboarding ({'Standalone Application' if is_sa else 'Portfolio Project'}).",
            })
        else:
            self._sync_console_view_mode(launch_cline=(self.agent_var.get() == "Cline"))
        self._last_new_project_result = out
        return out

    def _open_project_dialog(self, switch_to_console: bool = False) -> None:
        """Prompt user for a folder: auto-load if valid Cline project files exist, else open combined Project & Workspace form."""
        if self._chat_proc and self._chat_proc.poll() is None:
            return
        if not self._confirm_discard_dirty_task("opening a Project"):
            return
        bk.PROJECTS_ROOT.mkdir(parents=True, exist_ok=True)
        d = filedialog.askdirectory(
            parent=self,
            title="Open Project Folder (Auto-Loads Existing Project or Initializes New Project)",
            initialdir=str(bk.PROJECTS_ROOT),
        )
        if not d:
            return
        self.open_or_init_project_folder(d, switch_to_console=switch_to_console)

    def _finalize_created_project_form(self, res: dict, close_fn, *, switch_to_console: bool = False) -> None:
        close_fn()
        pname = res.get("name") or Path(res["project_dir"]).name
        extra_plats = list(res.get("extra_platforms") or [])
        self.create_project_in_dir(
            res["project_dir"], res["platform"],
            extra_folders=res.get("extra_folders") or [],
            include_targets=res.get("include_targets", True),
            web_server=res.get("web_server", ""), database=res.get("database", ""),
            project_name=pname, description=res.get("description", ""), extra_platforms=extra_plats,
            extra_ignores=res.get("extra_ignores"),
            move_reference_docs=bool(res.get("move_reference_docs", False)),
        )
        self._attach_project_wizard_targets(res, pname, add_active_folders=False)
        # Provision managed workspace under Projects\<Project Name>\ + app_profile.json + discovered skills
        if not self._start_hidden or getattr(self, "_projects_root_override", None) is not None:
            try:
                prov = bk.provision_managed_project_workspace(
                    pname, res["platform"], res["project_dir"],
                    projects_root=getattr(self, "_projects_root_override", None),
                    extra_project_types=extra_plats,
                    include_remote_access=bool(res.get("include_remote_access", True)),
                    include_local_llm=bool(res.get("include_local_llm", False)),
                    include_open_interpreter=bool(res.get("include_open_interpreter", False)),
                    description=res.get("description", ""),
                )
                self._last_provisioned_project = prov
                if bool(res.get("create_child_exe", False)) and not self._start_hidden and prov.get("profile_path"):
                    self.activity_var.set(f"Building stripped Child .exe for '{pname}' in background...")

                    def _bg_child(pp: str = str(prov["profile_path"]), od: str = str(res["project_dir"])) -> None:
                        bres = bk.build_child_exe_from_profile(pp, output_dir=od, app_root=IDE_ROOT)
                        msg_b = f"Child .exe built in {od}." if bres.get("ok") else f"Child .exe build failed: {bres.get('error') or bres.get('stderr', '')[:120]}"
                        self.after(0, lambda m=msg_b: self.activity_var.set(m))

                    threading.Thread(target=_bg_child, daemon=True).start()
            except Exception:
                pass
        self._sync_active_skills_and_targets(sync_workspace=True)
        self._sync_console_view_mode(launch_cline=(self.agent_var.get() == "Cline"))

    def open_or_init_project_folder(self, folder_path: str, *, switch_to_console: bool = False) -> dict | None:
        """Auto-load folder if valid Project.md + .clinerules + .clineignore exist; else show InlineOpenCreateProjectForm."""
        v = bk.validate_project_folder(folder_path)
        use_pm = False
        host = self._console_inline_host
        close_fn = self._close_console_inline_panel
        if v.get("valid"):
            res = self.open_project_dir(v["project_dir"], prompt_init=False)
            self._sync_active_skills_and_targets(sync_workspace=True)
            self._sync_console_view_mode(launch_cline=(self.agent_var.get() == "Cline"))
            return {"action": "loaded", "project_dir": v["project_dir"], "info": res}

        existing_tgts = bk.list_targets_db(db_path=self._db_path) if (not self._start_hidden or self._db_path is not None) else []
        panel = wiz_ui.InlineOpenCreateProjectForm(
            host,
            initial_dir=v.get("project_dir") or str(folder_path),
            missing_files=v.get("missing") or [],
            initial_platform=self.platform_var.get(),
            web_server=self.web_srv_var.get(),
            database=self.db_var.get(),
            existing_targets=existing_tgts,
            on_confirm=lambda r: self._finalize_created_project_form(r, close_fn, switch_to_console=switch_to_console),
            on_cancel=close_fn,
        )
        if use_pm:
            self._show_pm_inline_panel(panel)
        else:
            self._show_console_inline_panel(panel)
        return {"action": "form", "project_dir": v.get("project_dir") or str(folder_path), "missing": v.get("missing") or [], "panel": panel}

    def _browse_project_folder(self) -> None:
        if not self._confirm_discard_dirty_task("changing the Project folder"):
            return
        d = filedialog.askdirectory(
            parent=self,
            title="Select Project Folder",
            initialdir=self.topic_dir_var.get() or str(bk.DEV_ROOT),
        )
        if d:
            self.open_project_dir(d, prompt_init=True)

    def add_active_folder(self, folder_path: str) -> bool:
        """Add an additional active folder while keeping the Project folder strictly first."""
        norm = str(Path(folder_path)) if (folder_path or "").strip() else ""
        if not norm:
            return False
        folders = bk.normalize_folders(self.topic_dir_var.get().strip(), self._extra_folders + [norm])
        new_extras = folders[1:]
        if new_extras == self._extra_folders:
            return False
        self._extra_folders = new_extras
        self._sync_active_project_md()
        self._refresh_context_strip()
        return True

    def remove_active_folder(self, idx: int) -> None:
        if 0 <= idx < len(self._extra_folders):
            self._extra_folders.pop(idx)
            self._sync_active_project_md()
            self._refresh_context_strip()

    def _remove_extra_folder(self, idx: int) -> None:
        self.remove_active_folder(idx)

    def _render_turns_to_console(self, turns: list[tuple[str, str]]) -> None:
        self.chat_out.configure(state="normal")
        self.chat_out.delete("1.0", "end")
        for role, text in turns:
            if role == "user":
                self.chat_out.insert("end", "You:\n", "user")
            else:
                self.chat_out.insert("end", f"{self._effective_cli_agent(self.agent_var.get())}:\n", "cline")
            self.chat_out.insert("end", text + "\n\n")
        self.chat_out.see("end")
        self.chat_out.configure(state="disabled")

    def _norm_path(self, p: str) -> str:
        return str(Path(p)).lower().rstrip("\\/") if (p or "").strip() else ""

    def _confirm_discard_dirty_task(self, action_desc: str) -> bool:
        """If active Task has unsaved changes, ask Save / Discard / Cancel cleanly."""
        if not (self._task_dir and self._task_dirty):
            return True
        ans = messagebox.askyesnocancel(
            "Unsaved Task Changes",
            f"The active Task '{self._task_name}' has unsaved changes.\n\n"
            f"Save changes before {action_desc}?\n\n"
            "Yes = Save & Continue | No = Discard Changes | Cancel = Cancel",
            icon="warning",
            parent=self,
        )
        if ans is None:
            return False
        if ans is True:
            self.save_active_task()
        return True

    def mark_task_dirty(self) -> None:
        """Mark the currently loaded Task as having unsaved changes and refresh Task buttons."""
        if self._task_dir:
            self._task_dirty = True
            self._sync_task_buttons()

    def _sync_task_buttons(self) -> None:
        """Update Load/ReLoad and Save button captions, visual disabled styling & concise hover reasons."""
        busy = bool(self._chat_proc and self._chat_proc.poll() is None)
        if hasattr(self, "new_task_btn"):
            self._set_btn_state(
                self.new_task_btn,
                "disabled" if busy else "normal",
                tip=("Disabled while an AI request is running." if busy else "Create a new Task under Project\\Tasks\\ and start fresh."),
            )
        active_key = self._norm_path(self._task_dir)
        for tkey, (load_btn, save_btn, lbl, tname, msg_cnt) in list(self._task_buttons.items()):
            is_loaded = bool(active_key) and (tkey == active_key)
            if busy:
                self._set_btn_state(load_btn, "disabled", tip="Disabled while an AI request is running.")
                self._set_btn_state(save_btn, "disabled", tip="Disabled while an AI request is running.")
                continue
            if not is_loaded:
                load_btn.configure(text="Load")
                self._set_btn_state(load_btn, "normal", tip=f"Load Task '{tname}' into the Console.")
                self._set_btn_state(save_btn, "disabled", tip=f"Disabled: Task '{tname}' is not currently loaded.")
                lbl.configure(text=f"Task: {tname} ({msg_cnt} msg)")
            elif not self._task_dirty:
                load_btn.configure(text="Load")
                self._set_btn_state(load_btn, "disabled", tip=f"Disabled: Task '{tname}' is already loaded with no unsaved changes.")
                self._set_btn_state(save_btn, "disabled", tip=f"Disabled: no unsaved changes in Task '{tname}'.")
                lbl.configure(text=f"Task [Active]: {tname} ({len(self._chat_turns)} msg)")
            else:
                load_btn.configure(text="ReLoad")
                self._set_btn_state(load_btn, "normal", tip=f"ReLoad '{tname}' from disk (warns and discards unsaved changes; Cancel supported).")
                self._set_btn_state(save_btn, "normal", tip=f"Save latest unsaved changes, draft, Agent & LLM to Task '{tname}'.")
                lbl.configure(text=f"Task [Active*]: {tname} ({len(self._chat_turns)} msg - unsaved)")

    def new_task(self, task_name: str) -> dict | None:
        """Create a new Task under <Project Folder>\\Tasks\\ and load it clean."""
        if self._chat_proc and self._chat_proc.poll() is None:
            return None
        pdir = self.topic_dir_var.get().strip()
        if not pdir or not Path(pdir).is_dir():
            return None
        llm = bk.get_active_llm()
        ag = self.agent_var.get()
        rec = bk.create_task(
            pdir, task_name, platform=self.platform_var.get(),
            agent=ag, llm_provider=llm.get("provider", ""),
            llm_model=llm.get("model", ""), llm_base_url=llm.get("base_url", ""),
        )
        self._task_name = rec["name"]
        self._task_dir = rec["task_dir"]
        self._task_dirty = False
        self._saved_draft_text = ""
        self._task_llm = {
            "provider": rec["llm_provider"], "model": rec["llm_model"], "base_url": rec["llm_base_url"],
        }
        self._set_chat_in_text("")
        self._reset_console_transcript(f"New Task started: {rec['name']}")
        if not self._start_hidden or self._db_path is not None:
            try:
                bk.upsert_task_db(
                    pdir, rec["task_dir"], rec["name"], platform=self.platform_var.get(),
                    agent=ag, llm_provider=llm.get("provider", ""),
                    llm_model=llm.get("model", ""), llm_base_url=llm.get("base_url", ""),
                    db_path=self._db_path,
                )
                self._refresh_projects_tree(sync_disk=False)
            except Exception:
                pass
        self._refresh_context_strip()
        self._refresh_console_project_task_selectors()
        self._record_dev_event("Console", "new_task_btn", "create_task", {"name": rec["name"]}, {"task_dir": rec["task_dir"]})
        return rec

    def save_active_task(self, task_name: str = "") -> dict | None:
        """Save the active Task transcript, draft input, Agent, LLM & session under Project\\Tasks\\."""
        pdir = self.topic_dir_var.get().strip()
        if not pdir or not Path(pdir).is_dir():
            return None
        name = (task_name or self._task_name).strip()
        if not name:
            return None
        llm = bk.get_active_llm()
        ag = self.agent_var.get()
        draft = self.chat_in.get("1.0", "end-1c")
        rec = bk.save_task(
            pdir, name, list(self._chat_turns),
            session_id=self._conv_id, platform=self.platform_var.get(),
            task_dir=self._task_dir or None,
            agent=ag, llm_provider=llm.get("provider", ""),
            llm_model=llm.get("model", ""), llm_base_url=llm.get("base_url", ""),
            draft_prompt=draft,
        )
        self._task_name = rec["name"]
        self._task_dir = rec["task_dir"]
        self._task_dirty = False
        self._saved_draft_text = rec["draft_prompt"]
        self._task_llm = {
            "provider": rec["llm_provider"], "model": rec["llm_model"], "base_url": rec["llm_base_url"],
        }
        if not self._start_hidden or self._db_path is not None:
            try:
                bk.upsert_task_db(
                    pdir, rec["task_dir"], rec["name"], platform=self.platform_var.get(),
                    agent=ag, llm_provider=llm.get("provider", ""),
                    llm_model=llm.get("model", ""), llm_base_url=llm.get("base_url", ""),
                    db_path=self._db_path,
                )
                self._refresh_projects_tree(sync_disk=False)
            except Exception:
                pass
        self._refresh_context_strip()
        self._audit_event("task", "save", "ok", {"name": rec["name"], "turns": len(self._chat_turns), "agent": ag, "llm": llm.get("model", "")})
        self.activity_var.set(f"Saved Task: {rec['name']} ({Path(rec['task_dir']).name})")
        return rec

    def load_task_dir(self, task_dir: str, force: bool = False) -> dict | None:
        """Load or ReLoad a Task from <Project Folder>\\Tasks\\ into the Console."""
        if self._chat_proc and self._chat_proc.poll() is None:
            return None
        target_key = self._norm_path(task_dir)
        active_key = self._norm_path(self._task_dir)
        if not force and self._task_dirty and active_key:
            if target_key == active_key:
                ok = messagebox.askokcancel(
                    "ReLoad Task",
                    f"ReLoading Task '{self._task_name}' will discard your latest unsaved changes "
                    "and restore the last saved version.\n\nDo you want to continue?",
                    icon="warning",
                    parent=self,
                )
                if not ok:
                    return None
            else:
                if not self._confirm_discard_dirty_task("loading another Task"):
                    return None
        rec = bk.load_task(task_dir)
        if not rec:
            return None
        self._task_name = rec["name"]
        self._task_dir = rec["task_dir"]
        self._task_dirty = False
        self._conv_id = rec["session_id"] or None
        self._synced_stamp = ""
        self._native_opened = False
        self._llm_switched = False
        self._chat_turns = list(rec["turns"])
        draft = rec.get("draft_prompt") or ""
        self._saved_draft_text = draft
        self._set_chat_in_text(draft)
        saved_ag = rec.get("agent") or ""
        if saved_ag and saved_ag in list(self.agent_cb["values"]):
            self.agent_var.set(saved_ag)
            self._update_snap_btn_label()
        self._task_llm = {
            "provider": rec.get("llm_provider") or "",
            "model": rec.get("llm_model") or "",
            "base_url": rec.get("llm_base_url") or "",
        }
        if not self._start_hidden and self._task_llm["provider"] and self._task_llm["model"]:
            cur_llm = bk.get_active_llm()
            if (cur_llm.get("provider"), cur_llm.get("model"), cur_llm.get("base_url", "")) != (
                self._task_llm["provider"], self._task_llm["model"], self._task_llm["base_url"],
            ):
                try:
                    bk.set_active_llm(
                        self._task_llm["provider"], self._task_llm["model"], self._task_llm["base_url"],
                    )
                    self._refresh_llm_bar()
                except Exception:
                    pass
        self._render_turns_to_console(self._chat_turns)
        self._refresh_context_strip()
        self._refresh_console_project_task_selectors()
        self.activity_var.set(f"Loaded Task: {rec['name']} ({len(self._chat_turns)} message(s))")
        return rec

    def _new_task_dialog(self) -> None:
        if self._chat_proc and self._chat_proc.poll() is None:
            return
        if not self._confirm_discard_dirty_task("creating a New Task"):
            return
        host = "pm" if getattr(self.nb, "selected", 0) == 1 else "console"
        self.open_playbook_form(entity_type="task", host=host)

    def _set_chat_in_text(self, text: str = "") -> None:
        """Safely replace text in chat_in even if it is currently disabled."""
        prev = str(self.chat_in.cget("state"))
        if prev != "normal":
            self.chat_in.configure(state="normal")
        self.chat_in.delete("1.0", "end")
        if text:
            self.chat_in.insert("1.0", text)
        if prev != "normal":
            self.chat_in.configure(state=prev)

    def _compute_llm_pool_rag(self) -> str:
        """Compute LLM availability RAG: green (all LLMs online/ready), amber (>=1 LLM available), red (0 LLMs available)."""
        llm_cols = [v for k, v in self._led_states.items() if k.startswith("llm_") and v in ("red", "amber", "green")]
        if llm_cols:
            if all(c == "green" for c in llm_cols):
                return "green"
            if any(c in ("green", "amber") for c in llm_cols):
                return "amber"
            return "red"
        return "green" if self._llm_ready[0] else "red"

    def _compute_console_rag(self) -> str:
        """Compute aggregate RAG ('red' > 'amber' > 'green') from Folders, Targets & selected LLM availability."""
        op_vals = [
            v for k, v in self._led_states.items()
            if k in ("local",) or k.startswith("f") or k.startswith("t")
        ]
        op_vals.append(self._compute_llm_pool_rag())
        if "red" in op_vals:
            return "red"
        if "amber" in op_vals:
            return "amber"
        return "green"

    def _update_console_rag_colors(self) -> None:
        rag = self._compute_console_rag()
        prev_rag = getattr(self, "_console_rag", None)
        self._console_rag = rag
        if prev_rag == rag and getattr(self, "_ctx_rag_initialized", False):
            return
        self._ctx_rag_initialized = True
        if hasattr(self, "ctx_hdr"):
            if str(self.ctx_hdr.cget("bg")) != UI_HDR_BG or str(self.ctx_hdr.cget("fg")) != "#000000":
                self.ctx_hdr.configure(bg=UI_HDR_BG, fg="#000000")
        if hasattr(self, "ctx_status_lbl"):
            word = {"green": "Green", "amber": "Amber", "red": "Red"}.get(rag, "Green")
            want_fg = BRAG_STATUS_FG.get(rag, "#000000")
            if str(self.ctx_status_lbl.cget("text")) != word or str(self.ctx_status_lbl.cget("fg")) != want_fg:
                self.ctx_status_lbl.configure(text=word, bg=UI_HDR_BG, fg=want_fg)

    def _add_led_row(
        self,
        key: str,
        color: str,
        text: str,
        actions: list[tuple[str, object, str]] | None = None,
        tip: str = "",
        end_badge: tuple[str, str, str] | None = None,
        chat_url: str = "",
    ) -> list[tk.Button]:
        row = tk.Frame(self.ctx_list_frame, bg="#ffffff", height=self._px(24))
        row.pack_propagate(False)
        row.pack(fill="x", pady=1)
        created_btns: list[tk.Button] = []
        if actions:
            for lbl_txt, cmd, btip in reversed(actions):
                if lbl_txt == "__TOGGLE__":
                    sw_box = tk.Frame(row, bg="#ffffff")
                    sw_box.pack(side="right", padx=(6, 2))
                    sw_cap = tk.Label(
                        sw_box, text="Active", width=10, anchor="e",
                        bg="#ffffff", fg=BRAG_STATUS_FG["green"],
                        font=("Segoe UI", 8, "bold"), cursor="hand2",
                    )
                    sw_cap.pack(side="left", padx=(0, 4))
                    sw_var = tk.BooleanVar(value=True)
                    sw = ToggleSwitch(
                        sw_box, variable=sw_var, command=cmd,
                        width=self._px(34), height=self._px(18),
                        external_toggle=True, caption_lbl=sw_cap,
                    )
                    sw.pack(side="left")
                    self._bind_hover(sw, btip)
                    self._bind_hover(sw_cap, btip)
                    self._folder_row_widgets.extend([sw, sw_cap])
                    created_btns.insert(0, sw)
                    continue
                if lbl_txt in ("Browse", "Remove", "Setup"):
                    if not hasattr(self, "_inline_btn_font"):
                        self._inline_btn_font = tkfont.Font(root=self, family="Segoe UI", size=8, weight="bold")
                    uni_px = max(self._px(54), max(self._inline_btn_font.measure(t) for t in ("Browse", "Remove", "Setup")) + self._px(16))
                    bw = max(54, int(round(uni_px / max(1.0, self._dpi_scale))))
                else:
                    bw = 74 if lbl_txt in ("Enabled", "Disabled", "Off-Line") else (54 if len(lbl_txt) <= 6 else 62)
                wrap, btn = self._make_inline_btn(row, lbl_txt, cmd, btip, width=bw, height=22)
                wrap.pack(side="right", padx=(4, 0))
                self._folder_row_widgets.append(btn)
                created_btns.insert(0, btn)
        if key.startswith("llm_"):
            try:
                snum_k = int(key.split("_", 1)[1])
            except ValueError:
                snum_k = 0
            if snum_k:
                is_active_chat = bool(getattr(self, "_simple_chat_active", False) and getattr(self, "_simple_chat_slot", None) == snum_k)
                link_lbl = tk.Label(
                    row,
                    text=("Cline UI" if is_active_chat else "Chat UI"),
                    bg=("#1d4ed8" if is_active_chat else "#e8f0fe"),
                    fg=("#ffffff" if is_active_chat else "#1d4ed8"),
                    font=("Segoe UI", 8, "bold"),
                    cursor="hand2",
                    padx=7, pady=1, highlightthickness=1,
                    highlightbackground=("#1e40af" if is_active_chat else "#93c5fd"),
                )
                link_lbl._slot_num = snum_k  # type: ignore[attr-defined]
                link_lbl._chat_url = (chat_url or "").strip()  # type: ignore[attr-defined]
                link_lbl.bind("<Button-1>", lambda _e, sn=snum_k: self.toggle_simple_chat_ui(sn))
                link_lbl.bind("<Enter>", lambda _e, lw=link_lbl, sn=snum_k: self._style_llm_chat_pill(lw, sn, hover=True), add="+")
                link_lbl.bind("<Leave>", lambda _e, lw=link_lbl, sn=snum_k: self._style_llm_chat_pill(lw, sn, hover=False), add="+")
                slot_obj_k = next((x for x in self._llm_slots if int(x.get("slot") or 0) == snum_k), None)
                if slot_obj_k is not None and self._is_llm_chat_toggle_visible(snum_k, slot_obj_k):
                    link_lbl.pack(side="right", padx=(6, 4))
                    self._bind_hover(
                        link_lbl,
                        "Toggle back to Embedded Cline console"
                        if is_active_chat
                        else f"Toggle to Simple Python Chat UI connected to LLM {snum_k}",
                    )
                self._console_llm_chat_links[snum_k] = link_lbl
                self._folder_row_widgets.append(link_lbl)
        if end_badge is not None:
            b_txt, b_bg, b_fg = end_badge
            badge = tk.Label(row, text=b_txt, bg=b_bg, fg=b_fg, font=("Segoe UI", 8, "bold"), padx=6, pady=1)
            badge.pack(side="right", padx=(6, 2))
            if key.startswith("llm_"):
                try:
                    self._llm_in_use_badges[int(key.split("_", 1)[1])] = badge
                except ValueError:
                    pass
            if tip:
                self._bind_hover(badge, tip)
                self._ctx_hover_widgets.append(badge)
        cv = tk.Canvas(row, width=14, height=14, bg="#ffffff", highlightthickness=0)
        cv.pack(side="left", padx=(0, 6))
        oval = cv.create_oval(2, 2, 12, 12, fill=BRAG_DOT_HEX.get(color.lower(), "#9aa5b1"), outline="#000000", width=1)
        lbl = tk.Label(row, text=text, bg="#ffffff", fg="#000000", font=("Consolas", 9), anchor="w")
        lbl.pack(side="left", fill="x", expand=True)
        if tip:
            for hw in (row, cv, lbl):
                self._bind_hover(hw, tip)
                self._ctx_hover_widgets.append(hw)
        self._led_rows[key] = (cv, oval, lbl)
        return created_btns

    def _collect_console_targets(self) -> list[tuple[str, dict, bool]]:
        """Collect all connected targets plus any configured (not yet connected) target forms."""
        by_slot = {int(t.get("slot", 0)): t for t in bk.load_targets()}
        rows: list[tuple[str, dict, bool]] = []
        for sf in self._slots:
            if sf.slot in by_slot:
                rows.append((f"t{sf.slot}", by_slot[sf.slot], True))
            else:
                host = sf.host_var.get().strip()
                if host:
                    try:
                        cfg = sf.get_config()
                    except ValueError:
                        cfg = {"slot": sf.slot, "os": sf.os_var.get(), "protocol": "ssh-dpapi", "host": host, "port": 22, "user": sf.user_var.get().strip()}
                    cfg["alias"] = cfg.get("alias") or f"target{sf.slot}"
                    rows.append((f"t{sf.slot}", cfg, False))
        return rows

    def _brag_dot_color(self, brag: str) -> str:
        b = (brag or "").strip().lower()
        return b if b in ("blue", "green", "amber", "red") else "green"

    def _resolve_in_use_llm_slot(self) -> int | None:
        """Always resolve '<== Active Model' to the first available online & reachable LLM Server/Model (or None if none online)."""
        selected_nums = set(self.get_selected_llm_slots())
        pool = [s for s in self._llm_slots if s.get("enabled", 1) and int(s["slot"]) in selected_nums]
        if not pool:
            self._llm_in_use_slot = None
            return None
        online_pool = sorted(
            [
                s for s in pool
                if self._llm_slot_health_mode(int(s["slot"])) == "online" and (s.get("model") or "").strip()
            ],
            key=lambda s: int(s["slot"]),
        )
        if not online_pool:
            self._llm_in_use_slot = None
            return None
        if self._llm_in_use_slot is not None and any(int(s["slot"]) == self._llm_in_use_slot for s in online_pool):
            return self._llm_in_use_slot
        return int(online_pool[0]["slot"])

    def _format_llm_row_text(
        self, s: dict, col: str, msg: str, is_active: bool, is_manual: bool, selected_nums: set[int],
    ) -> str:
        snum = int(s["slot"])
        mdl = (s.get("model") or "").strip() or "(no model)"
        mark = " [Selected]" if (is_manual and snum in selected_nums) else ""
        arrow = " <== Active Model" if is_active else ""
        base = f"LLM {snum} [{s.get('tier', 'Local')}]{mark}: {s.get('name', '')} ({mdl}){arrow}"
        if col == "green":
            return base
        clean_msg = (msg or "").strip()
        if clean_msg and clean_msg.lower() != "ready":
            return f"{base}  -  {clean_msg}"
        return base

    def _style_llm_row_label(self, lbl: tk.Label, is_active: bool) -> None:
        want = ("bold" if is_active else "normal", "#000000")
        if getattr(lbl, "_last_row_style", None) == want:
            return
        lbl._last_row_style = want  # type: ignore[attr-defined]
        lbl.configure(
            font=("Consolas", 9, "bold") if is_active else ("Consolas", 9),
            fg="#000000",
        )

    def _set_led_row_visual(self, cv: tk.Canvas, oval: int, lbl: tk.Label, dot_hex: str, text: str, *, active: bool = False, muted: bool = False) -> None:
        """Update an LED row's dot, text, and font/color strictly when changed (zero redundant repaints)."""
        if getattr(cv, "_last_dot_hex", None) != dot_hex:
            cv._last_dot_hex = dot_hex  # type: ignore[attr-defined]
            cv.itemconfig(oval, fill=dot_hex)
        if str(lbl.cget("text")) != text:
            lbl.configure(text=text)
        if muted:
            want = ("normal", "#6c757d")
            if getattr(lbl, "_last_row_style", None) != want:
                lbl._last_row_style = want  # type: ignore[attr-defined]
                lbl.configure(font=("Consolas", 9), fg="#6c757d")
        else:
            self._style_llm_row_label(lbl, active)

    def _sync_llm_in_use_badges(self) -> None:
        active_slot = self._resolve_in_use_llm_slot()
        selected_nums = set(self.get_selected_llm_slots())
        is_manual = not self._llm_auto_var.get()
        for s in self._llm_slots:
            snum = int(s["slot"])
            rkey = f"llm_{snum}"
            if rkey not in self._led_rows:
                continue
            cv, oval, lbl = self._led_rows[rkey]
            hmode = self._llm_slot_health_mode(snum)
            is_off = (hmode != "online")
            is_on = bool(s.get("enabled", 1))
            if hmode == "checking" and is_on:
                mdl = (s.get("model") or "").strip() or "(no model)"
                _, det_msg = self._llm_slot_states.get(snum, ("gray", "Checking, please wait..."))
                self._set_led_row_visual(
                    cv, oval, lbl, BRAG_DOT_HEX["gray"],
                    f"LLM {snum} [{s.get('tier', 'Local')}]: {s.get('name', '')} ({mdl})  -  {det_msg or 'Checking, please wait...'}",
                    active=False, muted=False,
                )
                continue
            if not is_on or is_off:
                dot_col = ("red" if hmode == "server_offline" else "amber") if is_off else "gray"
                mdl = (s.get("model") or "").strip() or "(no model)"
                _, det_msg = self._llm_slot_states.get(snum, (dot_col, "Offline"))
                st_sfx = (det_msg or "Offline") if is_off else "Disabled"
                self._set_led_row_visual(
                    cv, oval, lbl, BRAG_DOT_HEX[dot_col],
                    f"LLM {snum} [{s.get('tier', 'Local')}]: {s.get('name', '')} ({mdl})  -  {st_sfx}",
                    active=False, muted=True,
                )
                continue
            col, msg = self._llm_slot_states.get(snum, ("green", "Ready"))
            is_active = (snum == active_slot)
            self._set_led_row_visual(
                cv, oval, lbl, BRAG_DOT_HEX.get(col, "#9aa5b1"),
                self._format_llm_row_text(s, col, msg, is_active, is_manual, selected_nums),
                active=is_active, muted=False,
            )
        self._refresh_ctx_header_summary()

    def _compute_llm_slot_display(
        self,
        s: dict,
        *,
        selected_nums: set[int],
        is_manual: bool,
        in_use_slot: int | None,
        disabled_suffix: str = "Disabled",
    ) -> dict:
        """Compute canonical (led_col, row_text, tip_text, is_active, is_muted, is_on, is_off, hmode) for an LLM slot."""
        snum = int(s["slot"])
        rkey = f"llm_{snum}"
        is_on = bool(s.get("enabled", 1))
        hmode = self._llm_slot_health_mode(snum)
        is_off = (hmode != "online")
        if is_on and not is_off:
            col, msg = self._llm_slot_states.get(snum, ("green", "Ready"))
            if col in ("green", "amber", "red") and snum in selected_nums:
                self._led_states[rkey] = col
            else:
                self._led_states.pop(rkey, None)
            is_active = (snum == in_use_slot)
            row_txt = self._format_llm_row_text(s, col, msg, is_active, is_manual, selected_nums)
            tip_txt = f"LLM {snum} ({col.upper()}{' | Active Model' if is_active else ''}): {msg}"
            return {"col": col, "row_txt": row_txt, "tip_txt": tip_txt, "active": is_active, "muted": False, "is_on": is_on, "is_off": is_off, "hmode": hmode}
        if hmode == "checking" and is_on:
            _, detail_msg = self._llm_slot_states.get(snum, ("gray", "Checking, please wait..."))
            self._led_states.pop(rkey, None)
            mdl = (s.get("model") or "").strip() or "(no model)"
            row_txt = f"LLM {snum} [{s.get('tier', 'Local')}]: {s.get('name', '')} ({mdl})  -  {detail_msg or 'Checking, please wait...'}"
            tip_txt = f"LLM {snum} (CHECKING): {detail_msg or 'Checking, please wait...'}"
            return {"col": "gray", "row_txt": row_txt, "tip_txt": tip_txt, "active": False, "muted": False, "is_on": is_on, "is_off": True, "hmode": hmode}
        if hmode == "loading":
            _, detail_msg = self._llm_slot_states.get(snum, ("amber", "Loading model..."))
            if snum in selected_nums and is_on:
                self._led_states[rkey] = "amber"
            else:
                self._led_states.pop(rkey, None)
            mdl = (s.get("model") or "").strip() or "(no model)"
            row_txt = f"LLM {snum} [{s.get('tier', 'Local')}]: {s.get('name', '')} ({mdl})  -  {detail_msg or 'Loading model...'}"
            tip_txt = f"LLM {snum} (LOADING): {detail_msg or 'Loading model...'}"
            return {"col": "amber", "row_txt": row_txt, "tip_txt": tip_txt, "active": False, "muted": False, "is_on": is_on, "is_off": True, "hmode": hmode}
        if is_off:
            col = "red" if hmode == "server_offline" else "amber"
            _, detail_msg = self._llm_slot_states.get(snum, (col, "Offline"))
            if snum in selected_nums and is_on:
                self._led_states[rkey] = col
            else:
                self._led_states.pop(rkey, None)
            mdl = (s.get("model") or "").strip() or "(no model)"
            row_txt = f"LLM {snum} [{s.get('tier', 'Local')}]: {s.get('name', '')} ({mdl})  -  {detail_msg or 'Offline'}"
            tip_txt = f"LLM {snum} (OFFLINE): {detail_msg or 'Offline'}"
            return {"col": col, "row_txt": row_txt, "tip_txt": tip_txt, "active": False, "muted": True, "is_on": is_on, "is_off": is_off, "hmode": hmode}
        self._led_states.pop(rkey, None)
        mdl = (s.get("model") or "").strip() or "(no model)"
        row_txt = f"LLM {snum} [{s.get('tier', 'Local')}]: {s.get('name', '')} ({mdl})  -  {disabled_suffix}"
        tip_txt = f"LLM {snum} (Disabled). Toggle switch to activate."
        return {"col": "gray", "row_txt": row_txt, "tip_txt": tip_txt, "active": False, "muted": True, "is_on": is_on, "is_off": is_off, "hmode": hmode}

    def _effective_console_chat_url(self, slot_num: int, slot: dict) -> str:
        """Return external browser Web UI URL only when the LLM slot is enabled, online, and not starting/stopping."""
        if not self._is_llm_chat_toggle_visible(slot_num, slot):
            return ""
        return bk.resolve_llm_chat_url(slot, probe_webui=False)

    def _is_llm_chat_toggle_visible(self, slot_num: int, slot: dict) -> bool:
        """Show the in-app 'Chat UI' <-> 'Cline' toggle pill for any enabled, online LLM slot."""
        snum = int(slot_num)
        if not bool(slot.get("enabled", 1)):
            return False
        if self._is_local_llm_slot(snum) and getattr(self, "_local_llm_toggle_busy", "") in ("starting", "verifying", "stopping"):
            return False
        return self._llm_slot_health_mode(snum) == "online"

    def _style_llm_chat_pill(self, lw: tk.Label, slot_num: int, *, hover: bool = False) -> None:
        is_act = bool(getattr(self, "_simple_chat_active", False) and getattr(self, "_simple_chat_slot", None) == int(slot_num))
        try:
            if is_act:
                lw.configure(text="Cline UI", bg=("#1e40af" if hover else "#1d4ed8"), fg="#ffffff", highlightbackground="#1e40af")
            else:
                lw.configure(text="Chat UI", bg=("#dbeafe" if hover else "#e8f0fe"), fg=("#1e40af" if hover else "#1d4ed8"), highlightbackground="#93c5fd")
        except tk.TclError:
            pass

    def _sync_llm_chat_link(self, slot_num: int, slot: dict) -> None:
        """Show, hide, or update an Active Project LLM row's 'Chat UI' <-> 'Cline' toggle pill in-place."""
        snum = int(slot_num)
        clw = getattr(self, "_console_llm_chat_links", {}).get(snum)
        if clw is None:
            return
        vis = self._is_llm_chat_toggle_visible(snum, slot)
        clw._chat_url = bk.resolve_llm_chat_url(slot, probe_webui=False) if vis else ""  # type: ignore[attr-defined]
        is_act = bool(getattr(self, "_simple_chat_active", False) and getattr(self, "_simple_chat_slot", None) == snum)
        row_lbl = self._led_rows.get(f"llm_{snum}", (None, None, None))[2]
        try:
            if vis:
                if not clw.winfo_manager():
                    pack_kw: dict = {"side": "right", "padx": (6, 4)}
                    if row_lbl is not None and row_lbl.winfo_exists():
                        pack_kw["before"] = row_lbl
                    clw.pack(**pack_kw)
                self._style_llm_chat_pill(clw, snum, hover=False)
                self._bind_hover(
                    clw,
                    "Toggle back to Embedded Cline console"
                    if is_act
                    else f"Toggle to Simple Python Chat UI connected to LLM {snum}",
                )
            else:
                if clw.winfo_manager():
                    clw.pack_forget()
                if is_act:
                    self.toggle_simple_chat_ui(None)
        except tk.TclError:
            pass

    def _sync_all_llm_chat_pills(self) -> None:
        for s in list(getattr(self, "_llm_slots", []) or []):
            try:
                self._sync_llm_chat_link(int(s.get("slot") or 0), s)
            except Exception:
                pass

    def _apply_chat_ui_theme(self, dark_cline: bool) -> None:
        """Apply Cline's dark TUI theme to Chat UI panels (or restore light theme for standard transcripts)."""
        try:
            if dark_cline:
                self.chat_out.configure(
                    bg="#0d1117", fg="#e6edf3", insertbackground="#58a6ff",
                    selectbackground="#264f78", selectforeground="#ffffff",
                    font=("Consolas", 10),
                )
                self.act_bar.configure(bg="#161b22", bd=0, relief="flat", highlightthickness=1, highlightbackground="#30363d")
                self._act_title_lbl.configure(text="\u25cf", bg="#161b22", fg="#3fb950", font=("Consolas", 9, "bold"))
                self._act_msg_lbl.configure(bg="#161b22", fg="#8b949e", font=("Consolas", 9))
                self._stop_btn_wrap.configure(bg="#161b22")
                self.inp_box.configure(bg="#161b22", padx=6, pady=6)
                self._send_btn_wrap.configure(bg="#161b22")
                self._chat_in_frame.configure(bg="#0d1117", highlightthickness=1, highlightbackground="#30363d", highlightcolor="#58a6ff")
                if not self._chat_prompt_lbl.winfo_manager():
                    self._chat_prompt_lbl.pack(side="left", fill="y", before=self.chat_in)
                self.chat_in.configure(
                    bg="#0d1117", fg="#e6edf3", insertbackground="#58a6ff",
                    selectbackground="#264f78", selectforeground="#ffffff",
                    font=("Consolas", 10), bd=0, highlightthickness=0, padx=2, pady=6,
                )
            else:
                self.chat_out.configure(
                    bg=UI_CARD_BG, fg="#000000", insertbackground="#000000",
                    font=("Segoe UI", 10),
                )
                self.act_bar.configure(bg=UI_BAR_BG, bd=1, relief="sunken", highlightthickness=0)
                self._act_title_lbl.configure(text="Activity:", bg=UI_BAR_BG, fg="#000000", font=("Segoe UI", 9, "bold"))
                self._act_msg_lbl.configure(bg=UI_BAR_BG, fg="#000000", font=("Consolas", 9))
                self._stop_btn_wrap.configure(bg=UI_BG)
                self.inp_box.configure(bg=UI_BG, padx=2, pady=2)
                self._send_btn_wrap.configure(bg=UI_BG)
                self._chat_in_frame.configure(bg=UI_BG, highlightthickness=0)
                if self._chat_prompt_lbl.winfo_manager():
                    self._chat_prompt_lbl.pack_forget()
                self.chat_in.configure(
                    bg="#ffffff", fg="#000000", insertbackground="#000000",
                    font=("Segoe UI", 10), bd=1, highlightthickness=0, padx=2, pady=2,
                )
        except tk.TclError:
            pass

    def _reset_simple_chat_view(self, *, cleared: bool = False) -> None:
        """Reset Simple Python Chat UI history & render the Cline-style dark TUI banner."""
        self._simple_chat_messages = []
        self._simple_chat_in_think = False
        snum = self._simple_chat_slot
        slot = next((x for x in self._llm_slots if int(x.get("slot") or 0) == int(snum or 0)), None)
        if slot is not None:
            mdl = str(slot.get("model") or "").strip() or "local-model"
            hdr_top = f"\u256d\u2500 Chat UI \u00b7 LLM {slot['slot']} [{slot.get('tier', 'Local')}] \u00b7 {slot.get('name', '')} ({mdl}) "
            ep = str(slot.get("base_url") or "").strip() or str(slot.get("provider") or "Cloud")
        else:
            hdr_top = "\u256d\u2500 Chat UI \u00b7 Active LLM "
            ep = ""
        rule_w = max(8, 76 - len(hdr_top))
        try:
            self.chat_out.configure(state="normal")
            self.chat_out.delete("1.0", "end")
            self.chat_out.insert("end", f"{hdr_top}{'\u2500' * rule_w}\n", "tui_box")
            if ep:
                self.chat_out.insert("end", f"\u2502  Endpoint: {ep}\n", "tui_meta")
            self.chat_out.insert("end", "\u2502  Commands: /clear reset history  \u00b7  /exit return to Cline  \u00b7  Enter send\n", "tui_meta")
            self.chat_out.insert("end", f"\u2570{'\u2500' * 76}\n", "tui_box")
            if cleared:
                self.chat_out.insert("end", "\n  [Conversation history cleared]\n", "tui_meta")
            self.chat_out.configure(state="disabled")
            self.chat_out.see("end")
        except tk.TclError:
            pass
        if cleared and hasattr(self, "activity_var"):
            self.activity_var.set("Chat UI \u2014 Conversation history cleared.")

    def toggle_simple_chat_ui(self, slot_num: int | None = None) -> bool:
        """Toggle Console instantaneously between Embedded Cline UI and Native Python Chat UI (CustomTkinter)."""
        if slot_num is None or (self._simple_chat_active and self._simple_chat_slot == int(slot_num)):
            self._simple_chat_active = False
            self._simple_chat_slot = None
            self._sync_console_view_mode(launch_cline=True)
            self._sync_all_llm_chat_pills()
            self._update_send_state(set_activity=False)
            if hasattr(self, "activity_var"):
                self.activity_var.set("Switched back to Embedded Cline UI.")
            return False

        snum = int(slot_num)
        slot = next((x for x in self._llm_slots if int(x.get("slot") or 0) == snum), None)
        if slot is None:
            return False
        self._simple_chat_active = True
        self._simple_chat_slot = snum
        self.chat_ui_panel.set_slot(slot)
        self._sync_console_view_mode(launch_cline=False)
        self._sync_all_llm_chat_pills()
        self._sync_composer_llm_readiness()
        if not self._start_hidden:
            self.chat_ui_panel.focus_input()
        mdl = str(slot.get("model") or "").strip() or "local-model"
        if hasattr(self, "activity_var"):
            self.activity_var.set(f"Chat UI connected to LLM {snum} ({mdl}).")
        return True

    def _list_active_project_tasks(self, *, include_closed: bool = False) -> list[dict]:
        """Return active Project's visible tasks from SQLite, excluding Hidden/soft-deleted tasks & their subtasks."""
        pdir = self.topic_dir_var.get().strip() if hasattr(self, "topic_dir_var") else ""
        if not pdir:
            return []
        try:
            p_res = str(Path(pdir).resolve()).lower()
        except OSError:
            p_res = pdir.lower()

        hidden_items = self._load_setup_hidden_items()
        hidden_ids: set[int] = set()
        hidden_dirs: set[str] = set()
        hidden_titles_no_id: set[str] = set()
        for hi in hidden_items:
            if str(hi.get("kind") or "").strip().lower() != "task":
                continue
            if hi.get("db_id") is not None:
                try:
                    hidden_ids.add(int(hi["db_id"]))
                except (TypeError, ValueError):
                    pass
            else:
                tuid = str(hi.get("task_uid") or "").strip()
                if tuid.startswith("dbtask_"):
                    try:
                        hidden_ids.add(int(tuid.split("_", 1)[1]))
                    except (TypeError, ValueError):
                        pass
            for dk in ("task_dir", "path"):
                dv = str(hi.get(dk) or "").strip()
                if dv:
                    hidden_dirs.add(dv.lower().rstrip("\\/"))
            if hi.get("db_id") is None and not (hi.get("task_dir") or hi.get("path")):
                lbl = str(hi.get("title") or hi.get("label") or "").strip().lower()
                if lbl:
                    hidden_titles_no_id.add(lbl)

        out: list[dict] = []
        try:
            for pr in bk.query_projects_db(db_path=self._db_path):
                fp = str(pr.get("folder_path") or "")
                try:
                    fp_res = str(Path(fp).resolve()).lower()
                except OSError:
                    fp_res = fp.lower()
                if fp_res != p_res:
                    continue
                direct_visible: list[dict] = []
                for t in (pr.get("tasks") or []):
                    if str(t.get("status") or "").lower() in ("deleted", "removed"):
                        continue
                    tid_raw = t.get("id")
                    tid_int = int(tid_raw) if tid_raw is not None else None
                    tdir_norm = str(t.get("task_dir") or "").strip().lower().rstrip("\\/")
                    t_title_l = str(t.get("title") or "").strip().lower()
                    if (tid_int is not None and tid_int in hidden_ids) or (tdir_norm and tdir_norm in hidden_dirs) or (t_title_l and t_title_l in hidden_titles_no_id):
                        continue
                    direct_visible.append(dict(t))
                # Exclude subtasks whose parent/ancestor task was hidden or soft-deleted
                vis_by_id = {int(t["id"]): t for t in direct_visible if t.get("id") is not None}
                for t in direct_visible:
                    pid_cur = t.get("parent_task_id")
                    seen: set[int] = set()
                    ancestor_hidden = False
                    while pid_cur not in (None, "", 0, "0"):
                        try:
                            pid_i = int(pid_cur)
                        except (TypeError, ValueError):
                            break
                        if pid_i in seen:
                            break
                        seen.add(pid_i)
                        if pid_i not in vis_by_id:
                            ancestor_hidden = True
                            break
                        pid_cur = vis_by_id[pid_i].get("parent_task_id")
                    if ancestor_hidden:
                        continue
                    st = str(t.get("status") or "Open").strip()
                    if (not include_closed) and st in ("Closed", "Completed"):
                        continue
                    out.append(t)
                break
        except Exception:
            pass
        return out

    def _snapshot_active_task_cline_session(
        self, *, data_dir: Path | None = None, archive_existing: bool = False,
    ) -> dict | None:
        """Persist the active Task's Cline session into SQLite tasks.cline_session_blob (and mirror to <Task Folder>\\cline_session\\)."""
        act_t = getattr(self, "_active_task_record", None)
        if not act_t or (not str(act_t.get("task_dir") or "").strip() and act_t.get("id") is None):
            return None
        tdir = str(act_t.get("task_dir") or "").strip()
        pdir = self.topic_dir_var.get().strip() if hasattr(self, "topic_dir_var") else ""
        sid = str(self._conv_id or act_t.get("cline_session_id") or "").strip()
        res = bk.save_task_cline_session(
            tdir, session_id=sid, task_id=act_t.get("id"), cwd=pdir,
            min_updated_at=str(getattr(self, "_active_task_started_at", "") or ""),
            data_dir=data_dir, db_path=self._db_path, archive_existing=archive_existing,
        )
        if res.get("ok") and res.get("session_id"):
            new_sid = str(res["session_id"])
            self._conv_id = new_sid
            act_t["cline_session_id"] = new_sid
            if not res.get("saved_to_db"):
                with contextlib.suppress(Exception):
                    bk.set_task_cline_session_id_db(
                        task_id=act_t.get("id"), task_dir=tdir, session_id=new_sid, db_path=self._db_path,
                    )
        return res

    def activate_task_in_cline(
        self,
        task_rec: dict,
        *,
        confirm_if_busy: bool = True,
        data_dir: Path | None = None,
        launch_cline: bool = True,
    ) -> dict:
        """Load/resume a Task in Embedded Cline together with its own stored Cline session from SQLite."""
        phase = str(getattr(self, "_thinking_state", {}).get("phase") or "done")
        if confirm_if_busy and phase in ("loading", "thinking", "responding") and not self._start_hidden:
            ok_sw = messagebox.askyesno(
                "Switch Active Task?",
                "Cline is currently processing a turn.\n\nStop the current turn and switch to this Task?",
                parent=self,
            )
            if not ok_sw:
                return {"ok": False, "cancelled": True}

        try:
            self._snapshot_active_task_cline_session(data_dir=data_dir)
        except Exception:
            pass

        tdir = str(task_rec.get("task_dir") or "").strip()
        title = str(task_rec.get("title") or (Path(tdir).name if tdir else "Task")).strip()
        pdir = self.topic_dir_var.get().strip() if hasattr(self, "topic_dir_var") else str(IDE_ROOT)
        loaded = (
            bk.load_task_cline_session(
                tdir, task_id=task_rec.get("id"), target_cwd=pdir, data_dir=data_dir, db_path=self._db_path,
            )
            if (tdir or task_rec.get("id") is not None)
            else {"ok": False, "session_id": "", "message_count": 0, "hydrated": False}
        )
        sid = str(loaded.get("session_id") or task_rec.get("cline_session_id") or "").strip()

        self._active_task_record = dict(task_rec)
        self._active_task_record["cline_session_id"] = sid
        self._active_task_started_at = time.strftime("%Y-%m-%dT%H:%M:%S")
        self._conv_id = sid or None
        self._synced_stamp = ""
        self._last_task_session_snap_stamp = ""
        # Hydrate in-memory turns for the switched Task so Verify Plan & transcript reflect it immediately
        restored_turns: list[tuple[str, str]] = []
        if sid:
            base_d = Path(data_dir) if data_dir is not None else bk.portable_cline_data_dir()
            for cand in (base_d / "sessions" / sid / f"{sid}.messages.json", base_d / "sessions" / sid / f"{sid}.json"):
                if cand.is_file():
                    restored_turns = bk.read_session_turns(str(cand))
                    if restored_turns:
                        break
        self._chat_turns = list(restored_turns)
        if hasattr(self, "console_task_var"):
            self.console_task_var.set(title)

        if launch_cline and hasattr(self, "cline_embed") and self.cline_embed is not None:
            if not self._start_hidden:
                self._sync_console_view_mode(launch_cline=False)
                self._preflight_trim_cline_session(pdir or str(IDE_ROOT), self._conv_id, task_dir=tdir)
                self.cline_embed.start(pdir or str(IDE_ROOT), self._conv_id, force_restart=True)
                self._schedule_local_kv_prewarm(delay_ms=1600, work_dir=pdir or str(IDE_ROOT), conv_id=self._conv_id)
            else:
                self.cline_embed._conv_id = self._conv_id
                self.cline_embed._cwd = pdir or str(IDE_ROOT)

        self._ctx_structure_sig = None
        self._refresh_current_plan_state()
        self._sync_verify_plan_btn()
        self.save_cline_session_prefs()
        self._refresh_context_strip()
        msg = (
            f"Resumed Task '{title}' with saved Cline session {sid} ({loaded.get('message_count', 0)} msg(s))."
            if sid else f"Loaded Task '{title}' with a fresh Cline session."
        )
        if hasattr(self, "activity_var"):
            self.activity_var.set(msg)
        if hasattr(self, "help_var"):
            self.help_var.set(msg)
        return {"ok": True, "task_dir": tdir, "title": title, "session_id": sid, "loaded": loaded}

    def _update_context_strip_in_place(self, listed_llms: list[dict]) -> None:
        """Update Active LLM rows & full Active Project header summary in place with zero widget destruction (zero flicker)."""
        p_col, _p_txt, _p_tip = self._format_project_root_row()
        self._led_states["local"] = p_col
        selected_nums = set(self.get_selected_llm_slots())
        is_manual = not self._llm_auto_var.get()
        in_use_slot = self._resolve_in_use_llm_slot()
        for s in listed_llms:
            snum = int(s["slot"])
            rkey = f"llm_{snum}"
            d = self._compute_llm_slot_display(s, selected_nums=selected_nums, is_manual=is_manual, in_use_slot=in_use_slot)
            if rkey in self._led_rows:
                cv, oval, lbl = self._led_rows[rkey]
                self._set_led_row_visual(cv, oval, lbl, BRAG_DOT_HEX.get(d["col"], "#9aa5b1"), d["row_txt"], active=d["active"], muted=d["muted"])
                self._hover_tips[lbl] = d["tip_txt"]
                self._hover_tips[cv] = d["tip_txt"]
            con_sw = getattr(self, "_console_llm_toggle_switches", {}).get(snum)
            if con_sw is not None:
                self._style_llm_toggle_widget(con_sw, snum, d["is_on"], offline=d["is_off"], health_mode=d["hmode"])
            self._sync_llm_chat_link(snum, s)
        avail_sig = tuple(
            (int(s["slot"]), bool(s.get("enabled", 1)), self._llm_slot_health_mode(int(s["slot"])), str(s.get("model") or "").strip())
            for s in sorted(self._llm_slots, key=lambda x: int(x["slot"]))
        )
        if avail_sig != getattr(self, "_llm_menu_avail_sig", None):
            self._llm_menu_avail_sig = avail_sig
            self._refresh_llm_dropdown()
        self._sync_add_llm_button()
        self._refresh_ctx_header_summary()
        self._update_send_state(set_activity=False)

    def _refresh_context_strip(self) -> None:
        if getattr(self, "_building_ui", False):
            return
        self._sync_active_skills_and_targets(sync_workspace=False)
        p_col, _p_txt, _p_tip = self._format_project_root_row()
        listed_llms = self._get_listed_llm_slots()
        show_llm_remove = len(listed_llms) > 1
        sig = ("llms", tuple(int(s["slot"]) for s in listed_llms), show_llm_remove)
        if sig == self._ctx_structure_sig and (self._led_rows or not listed_llms):
            self._update_context_strip_in_place(listed_llms)
            return
        self._ctx_structure_sig = sig
        self._ctx_row_rebuilds = getattr(self, "_ctx_row_rebuilds", 0) + 1
        for old_w in self._folder_row_widgets + self._ctx_hover_widgets:
            self._hover_tips.pop(old_w, None)
        self._folder_row_widgets.clear()
        self._ctx_hover_widgets.clear()
        self._task_buttons.clear()
        self._llm_in_use_badges.clear()
        self._console_llm_toggle_btns.clear()
        for w in self.ctx_list_frame.winfo_children():
            w.destroy()
        self._led_rows.clear()
        self._led_states.clear()
        self._led_states["local"] = p_col

        # LLM RAG Indicators + Inline Change / Active Toggle Switch / Remove (Project details live in the Active Project header)
        selected_nums = set(self.get_selected_llm_slots())
        is_manual = not self._llm_auto_var.get()
        in_use_slot = self._resolve_in_use_llm_slot()
        self._console_llm_change_btns: dict[int, tk.Button] = {}
        self._console_llm_remove_btns: dict[int, tk.Button] = {}
        self._console_llm_toggle_switches: dict[int, ToggleSwitch] = {}
        self._console_llm_chat_links: dict[int, tk.Label] = {}
        listed_llms = self._get_listed_llm_slots()
        show_llm_remove = len(listed_llms) > 1
        for s in listed_llms:
            snum = int(s["slot"])
            d = self._compute_llm_slot_display(s, selected_nums=selected_nums, is_manual=is_manual, in_use_slot=in_use_slot)
            t_tip = (
                f"Checking LLM {snum}, please wait..."
                if d["hmode"] == "checking"
                else (
                    f"LLM {snum} server is OFFLINE."
                    if d["hmode"] == "server_offline"
                    else (
                        f"LLM {snum} server is online, but the configured model is unavailable."
                        if d["hmode"] == "model_unavailable"
                        else f"LLM {snum} is {'ACTIVE (Green). Toggle switch to turn off.' if d['is_on'] else 'OFF. Toggle switch to activate.'}"
                    )
                )
            )
            llm_actions: list[tuple[str, Any, str]] = [
                ("Setup", lambda n=snum: self._change_console_llm_slot(n), f"Configure LLM {snum} Server, Model, and optional Context / Load settings."),
                ("__TOGGLE__", lambda n=snum: self._toggle_llm_slot(n, from_console=True), t_tip),
            ]
            if show_llm_remove:
                llm_actions.append(
                    ("Remove", lambda n=snum: self._remove_console_llm_slot(n), f"Remove LLM {snum} from Console Active Workspace (available whenever more than one LLM is listed)."),
                )
            chat_u = self._effective_console_chat_url(snum, s)
            btns = self._add_led_row(f"llm_{snum}", d["col"], d["row_txt"], actions=llm_actions, tip=d["tip_txt"], chat_url=chat_u)
            if btns:
                self._console_llm_change_btns[snum] = btns[0]
                if len(btns) >= 2:
                    self._console_llm_toggle_btns[snum] = btns[1]
                    if isinstance(btns[1], ToggleSwitch):
                        self._console_llm_toggle_switches[snum] = btns[1]
                    self._style_llm_toggle_widget(btns[1], snum, d["is_on"], offline=d["is_off"], health_mode=d["hmode"])
                if len(btns) >= 3:
                    self._console_llm_remove_btns[snum] = btns[2]
            if f"llm_{snum}" in self._led_rows:
                if not d["muted"]:
                    self._style_llm_row_label(self._led_rows[f"llm_{snum}"][2], d["active"])
                else:
                    self._led_rows[f"llm_{snum}"][2].configure(font=("Consolas", 9), fg="#6c757d")

        # Workspaces & active LLM live cleanly in the Active Workspace header; folders live in Project Setup
        self._console_target_btns: dict[int, tuple[tk.Button, ...]] = {}
        self._sync_add_llm_button()
        self._refresh_ctx_header_summary()
        self._update_send_state()
        self._sync_console_toolbar_visibility()
        self._autosize_ctx_box(max_items=self.MAX_LISTED_LLMS)
        self.after_idle(self._update_ctx_more_indicator)



















    def _append_chat(self, prefix: str, tag: str, body: str) -> None:
        self.chat_out.configure(state="normal")
        if prefix:
            self.chat_out.insert("end", f"{prefix}\n", tag)
        self.chat_out.insert("end", body.strip() + "\n\n")
        self.chat_out.see("end")
        self.chat_out.configure(state="disabled")
        self._sync_cancel_clear_btn()

    def _sync_llm_ready_from_slot_states(self) -> None:
        """Keep Console Send gate (_llm_ready) synchronized with live LLM slot health probes."""
        enabled = [s for s in self._llm_slots if s.get("enabled", 1)]
        if not enabled:
            return
        if self._llm_auto_var.get():
            candidates = enabled
        else:
            sel = set(self.get_selected_llm_slots())
            candidates = [s for s in enabled if int(s["slot"]) in sel] or enabled
        probed = [(s, self._llm_slot_states.get(int(s["slot"]))) for s in candidates]
        probed_known = [(s, st) for s, st in probed if st and st[0] in ("green", "amber", "red")]
        if not probed_known:
            return
        healthy = [(s, st) for s, st in probed_known if st[0] in ("green", "amber")]
        if healthy:
            s0, st0 = healthy[0]
            self._llm_ready = (True, st0[1] or f"LLM ready ({s0.get('provider')}/{s0.get('model_id')})")
        elif len(probed_known) == len(candidates):
            s0, st0 = probed_known[0]
            self._llm_ready = (False, st0[1] or f"LLM {s0.get('slot')} is offline.")
        self._refresh_ctx_header_summary()

    def _refresh_llm_bar(self) -> None:
        llm = bk.get_active_llm()
        if not self._start_hidden:
            try:
                bk.sync_gemini_relay(llm)
            except Exception:
                pass
        self._llm_ready = (False, f"Checking LLM availability ({llm['provider']}/{llm['model']})...")
        self._update_send_state()

        def worker():
            self._q.put(("llm_ready", bk.check_llm_reachable(llm)))

        threading.Thread(target=worker, daemon=True).start()

    def _update_snap_btn_label(self) -> None:
        if not hasattr(self, "show_agent_btn"):
            return
        ag = self.agent_var.get()
        tip = f"Open {ag} in a floating window that you can move and resize freely (synced with the active task)."
        self.show_agent_btn.configure(text="Show\nAgent")
        self._hover_tips[self.show_agent_btn] = tip

    def _effective_cli_agent(self, agent: str) -> str:
        return agent

    def _sync_cancel_clear_btn(self) -> None:
        """Keep Console Activity Cancel/Clear button caption & enabled state synced with processing/content state."""
        if not hasattr(self, "stop_btn"):
            return
        busy = bool(self._chat_busy or (self._chat_proc and self._chat_proc.poll() is None))
        if busy:
            self.stop_btn.configure(text="Cancel")
            self._set_btn_state(self.stop_btn, "normal", tip="Cancel the currently running AI request immediately.")
            return
        has_resp = bool(self.chat_out.get("1.0", "end").strip()) if hasattr(self, "chat_out") else False
        has_inp = bool(self.chat_in.get("1.0", "end").strip()) if hasattr(self, "chat_in") else False
        self.stop_btn.configure(text="Clear")
        if has_resp or has_inp:
            self._set_btn_state(
                self.stop_btn, "normal",
                tip="Clear both the Response panel above and the Send input box below.",
            )
        else:
            self._set_btn_state(
                self.stop_btn, "disabled",
                tip="Disabled: no AI request is running and both Response and Send panels are already empty.",
            )

    def _on_cancel_or_clear(self) -> None:
        """Activity button handler: Cancel running request if busy, otherwise Clear Response and Send panels."""
        busy = bool(self._chat_busy or (self._chat_proc and self._chat_proc.poll() is None))
        if busy:
            self._stop_chat()
            return
        if getattr(self, "_simple_chat_active", False):
            self._reset_simple_chat_view(cleared=True)
            self._set_chat_in_text("")
            self._update_send_state(set_activity=False)
            return
        self._reset_console_transcript("Idle - Cleared Response and Send panels")
        self._set_chat_in_text("")
        self._update_send_state(set_activity=False)

    def _update_send_state(self, set_activity: bool = True) -> None:
        self._update_console_rag_colors()
        self._sync_task_buttons()
        llm_rag = self._compute_llm_pool_rag()
        has_any_llm = llm_rag in ("green", "amber")
        busy = bool(self._chat_busy or (self._chat_proc and self._chat_proc.poll() is None))

        agent = self.agent_var.get()
        cli_agent = self._effective_cli_agent(agent)
        if hasattr(self, "show_agent_btn"):
            can_show = agent not in ("(None Installed)", "Direct Chat")
            self._set_btn_state(
                self.show_agent_btn, "normal" if can_show else "disabled",
                tip=(
                    f"Open {agent} in a floating window that you can move and resize freely (synced with the active task)."
                    if can_show else "Disabled: Direct Chat runs natively inside the Console tab (switch Agent to Cline for an external window)."
                ),
            )
        dir_ok = self._led_states.get("local") == "green"
        has_project = bool(self.topic_dir_var.get().strip())
        self._sync_console_toolbar_visibility()
        if hasattr(self, "console_new_task_btn"):
            self._set_btn_state(
                self.console_new_task_btn, "normal" if dir_ok else "disabled",
                tip=("Attach a new Task to the current Project." if dir_ok else "Disabled: select or open a valid Project folder first."),
            )
        if hasattr(self, "add_folder_btn"):
            self._set_btn_state(
                self.add_folder_btn, "normal" if dir_ok else "disabled",
                tip=("Add an additional active folder to the current project (Project Folder always remains first)." if dir_ok else "Disabled: select or open a valid Project folder first."),
            )

        if busy:
            self._set_btn_state(self.send_btn, "disabled", tip="Disabled while an AI request is running.")
            self._sync_cancel_clear_btn()
            return

        if getattr(self, "_simple_chat_active", False):
            if str(self.chat_in.cget("state")) != "normal":
                self.chat_in.configure(state="normal", bg="#0d1117", fg="#e6edf3")
            has_txt = bool(self.chat_in.get("1.0", "end").strip())
            self._set_btn_state(
                self.send_btn, ("normal" if has_txt else "disabled"),
                tip=("Send message to Chat UI (Enter; /clear; /exit)." if has_txt else "Disabled: type a message, /clear, or /exit."),
            )
            self._sync_cancel_clear_btn()
            return

        # User text input box is enabled whenever at least one LLM is online & available, disabled when none are.
        if has_any_llm:
            if str(self.chat_in.cget("state")) != "normal":
                self.chat_in.configure(state="normal", bg=UI_CARD_BG)
        else:
            if str(self.chat_in.cget("state")) != "disabled":
                self.chat_in.configure(state="disabled", bg=BTN_DIS_BG)

        if cli_agent != "Direct Chat" and cli_agent not in self._agent_cli_cache:
            self._agent_cli_cache[cli_agent] = bk.find_agent_cli(cli_agent)
        reason = ""
        direct_no_proj = (cli_agent == "Direct Chat") and (not has_project)
        folder_cols = [v for k, v in self._led_states.items() if k == "local" or k.startswith("f")]
        if agent == "(None Installed)" or (cli_agent != "Direct Chat" and not self._agent_cli_cache.get(cli_agent)):
            reason = f"Not Ready: {cli_agent} CLI is not installed - install it on the Software tab."
        elif not has_any_llm:
            reason = (
                f"No active (online) LLM servers/models available — {self._offline_llm_action_hint()} or enable/configure an online LLM in Active Project."
            )
        elif (not direct_no_proj) and (not dir_ok):
            reason = "Not Ready: Project folder does not exist - click 'Browse', 'Open Project', or 'New Project'."
        elif (not direct_no_proj) and any(c != "green" for c in folder_cols):
            reason = "Not Ready: One or more active folders do not exist - click 'Browse' or 'Remove' in Active Folders & Computers."
        else:
            target_cols = [v for k, v in self._led_states.items() if k.startswith("t")]
            if target_cols and not all(c == "green" for c in target_cols):
                reason = "Not Ready: All configured targets must be reachable and connected (Green) - connect on the Computers tab or click 'Check Targets'."

        if reason:
            self._set_btn_state(self.send_btn, "disabled", tip=reason)
            if set_activity:
                self.activity_var.set(reason)
        elif not self.chat_in.get("1.0", "end").strip():
            self._set_btn_state(self.send_btn, "disabled", tip="Disabled: type an instruction in the input box first.")
            if set_activity:
                if llm_rag == "amber":
                    self.activity_var.set("Idle - Partial LLMs online (type an instruction below to enable Send).")
                else:
                    self.activity_var.set("Idle - Ready (type an instruction below to enable Send).")
        elif llm_rag == "amber":
            self._set_btn_state(
                self.send_btn, "normal",
                tip="Send using available online LLM(s) (some LLMs offline/warning — Enter; Shift+Enter for newline).",
            )
            if set_activity:
                self.activity_var.set("Idle - Partial LLMs online (click Send or press Enter).")
        else:
            self._set_btn_state(self.send_btn, "normal", tip="Send your instruction to the active AI agent (Enter; Shift+Enter for newline).")
            if set_activity:
                self.activity_var.set("Idle - Ready (click Send or press Enter).")
        self._sync_cancel_clear_btn()






    def _llm_signature(self, llm: dict) -> str:
        return f"{llm.get('provider', '')}|{llm.get('model', '')}|{llm.get('base_url', '')}"

    def _toggle_web_search(self, *, data_dir: Path | None = None) -> bool:
        try:
            bk.register_portable_web_search_mcp(bk.IDE_ROOT, data_dir=data_dir)
            bk.register_portable_docs_mcp(bk.IDE_ROOT, data_dir=data_dir)
        except Exception:
            pass
        state = bk.set_web_search_enabled(bool(self.web_var.get()), data_dir=data_dir)
        self.web_var.set(state)
        if data_dir is None:
            try:
                bk.set_app_kv("web_search_user_pref", "1" if state else "0", db_path=self._db_path)
            except Exception:
                pass
            self.save_cline_session_prefs()
        self.activity_var.set(f"Web Search MCPs {'ENABLED' if state else 'DISABLED'} (syncing Cline & LLM indicators...)")
        # Reload running embedded Cline so MCP toolset immediately reflects Web Search ON/OFF
        if (
            not self._start_hidden
            and self.agent_var.get() == "Cline"
            and hasattr(self, "cline_embed")
            and self.cline_embed is not None
            and bool(self.cline_embed.is_running)
        ):
            work_dir = self.topic_dir_var.get().strip() or str(IDE_ROOT)
            self.cline_embed.start(work_dir, self._conv_id, force_restart=True)
        if not self._start_hidden:
            self._probe_all_llm_slots()
        self.activity_var.set(f"Web Search {'ENABLED' if state else 'DISABLED (air-gapped for security)'}")
        return bool(state)

    def _poll_session_sync(self) -> None:
        self._session_sync_job = None
        if getattr(self, "_closing", False):
            return
        self._sync_cline_mode_from_disk()
        self._sync_cline_session(auto=True)
        try:
            self._session_sync_job = self.after(1500, self._poll_session_sync)
        except tk.TclError:
            pass

    def _sync_cline_session(self, auto: bool = True) -> None:
        if self._chat_proc and self._chat_proc.poll() is None:
            return
        if self.agent_var.get() != "Cline":
            return
        work_dir = self.topic_dir_var.get().strip()
        sess = bk.get_cline_session(session_id=self._conv_id, cwd=work_dir)
        if self._native_opened:
            latest_cwd = bk.get_cline_session(session_id=None, cwd=work_dir)
            if latest_cwd and (not sess or latest_cwd["updated_at"] > sess["updated_at"]):
                sess = latest_cwd
        if not sess:
            if not auto:
                self.activity_var.set("No shared Cline session found yet for this folder.")
            return
        stamp = f"{sess['session_id']}|{sess['updated_at']}"
        embed_running = bool(getattr(self, "cline_embed", None) is not None and self.cline_embed.is_running)
        if auto and (not self._conv_id and not self._native_opened and not embed_running):
            return
        if stamp == self._synced_stamp and auto:
            return
        turns = bk.read_session_turns(sess["messages_path"])
        if not turns:
            return
        self._conv_id = sess["session_id"]
        self._synced_stamp = stamp
        changed = list(turns) != self._chat_turns
        self._chat_turns = list(turns)
        self._refresh_current_plan_state(self._chat_turns)
        self._sync_verify_plan_btn()
        self.chat_out.configure(state="normal")
        self.chat_out.delete("1.0", "end")
        for role, text in turns:
            if role == "user":
                self.chat_out.insert("end", "You:\n", "user")
            else:
                self.chat_out.insert("end", "Cline:\n", "cline")
            self.chat_out.insert("end", text + "\n\n")
        self.chat_out.see("end")
        self.chat_out.configure(state="disabled")
        if changed:
            self.mark_task_dirty()
            try:
                self._sync_active_project_md(cline_session_id=self._conv_id)
            except Exception:
                pass
        if getattr(self, "_active_task_record", None) and stamp != getattr(self, "_last_task_session_snap_stamp", ""):
            self._last_task_session_snap_stamp = stamp
            with contextlib.suppress(Exception):
                self._snapshot_active_task_cline_session()
        self.activity_var.set(f"Synced [{sess['source']}] session {sess['session_id']} ({len(turns)} message(s)).")

    def _stop_chat(self) -> None:
        stopped = False
        if self._chat_cancel_ev is not None:
            self._chat_cancel_ev.set()
            stopped = True
        proc = self._chat_proc
        if proc and proc.poll() is None:
            try:
                if bk.sb.IS_WINDOWS:
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        timeout=4, creationflags=bk._NO_WIN,
                    )
                else:
                    proc.terminate()
            except Exception:
                try:
                    proc.terminate()
                except Exception:
                    pass
            stopped = True
        if stopped:
            self.activity_var.set("Cancelled by user.")

    def _build_cline_cmd(
        self,
        agent_bin: str,
        work_dir: str,
        llm: dict,
        prompt_text: str,
        conv_id: str | None = None,
        compact_system: str = "",
    ) -> list[str]:
        # Resolve cline.cmd directly to [node.exe, .../node_modules/cline/bin/cline] to bypass cmd.exe truncation/pipe bugs.
        # NOTE: Never pass --id alongside --json: Cline CLI v3.0.76 rejects --json + --id as unsupported interactive mode.
        # Multi-turn continuity in --json mode is carried via the compact conversation handoff preamble instead.
        _ = conv_id
        cmd = bk.resolve_cline_invocation(agent_bin) + bk.portable_cline_cli_args() + ["--json", "-c", work_dir]
        cli_prov = bk.cline_cli_provider_id(llm)
        model = (llm.get("model") or "").strip()
        if cli_prov and cli_prov != "unknown":
            cmd.extend(["-P", cli_prov])
        if model and model != "unknown":
            cmd.extend(["-m", model])
        if compact_system:
            cmd.extend(["-s", compact_system])
        if self.mode_var.get() == "Plan":
            cmd.append("--plan")
        safe_prompt = (prompt_text or "").strip()
        if len(safe_prompt) > 28000:
            safe_prompt = safe_prompt[:27960] + "\n...[truncated]"
        # Cline CLI v3.0.76 rejects bare single-word prompts (no whitespace) as "Unknown command or unquoted prompt"
        if " " not in safe_prompt and "\n" not in safe_prompt:
            safe_prompt = f"User request: {safe_prompt}"
        if safe_prompt.startswith("-"):
            safe_prompt = " " + safe_prompt
        cmd.append(safe_prompt)
        return cmd


    def _send_direct_chat(
        self,
        prompt: str,
        work_dir: str,
        llm: dict,
        slot_num: int | None,
        eff_ctx: int,
        eff_max_tok: int,
        slot_obj: dict | None = None,
        caption: str = "",
    ) -> None:
        """Send a compact Direct Chat HTTP request (OpenAI-compatible or Gemini) without Cline's ~15k agent overhead."""
        prior_turns = list(self._chat_turns)
        cur_sig = self._llm_signature(llm)
        resp_caption = caption or bk.format_llm_response_caption(
            "Direct Chat", slot=slot_obj, llm=llm, is_actionable=False,
        )
        llm_short = (
            f"LLM {slot_obj['slot']}: {slot_obj.get('name', '')}"
            if (slot_obj and slot_obj.get("slot"))
            else f"{llm.get('provider')}/{llm.get('model')}"
        )
        self._set_chat_in_text("")
        self._append_chat("You:", "user", prompt)
        self._chat_turns.append(("user", prompt))
        self.mark_task_dirty()
        self._chat_busy = True
        cancel_ev = threading.Event()
        self._chat_cancel_ev = cancel_ev
        self._set_btn_state(self.send_btn, "disabled", tip="Disabled while an AI request is running.")
        self._sync_cancel_clear_btn()
        self.activity_var.set(f"Sending to {llm_short}...")
        sys_prompt = bk.build_direct_chat_system_prompt(
            self.topic_var.get(), work_dir,
            project_name=self._project_name, task_name=self._task_name,
        )
        web_on = bool(self.web_var.get())

        def direct_worker():
            try:
                ok, reply, meta = bk.send_direct_chat_message(
                    llm, prompt, history=prior_turns, system_prompt=sys_prompt,
                    context_window=eff_ctx, max_tokens=eff_max_tok,
                    on_status=lambda s: self._q.put(("act", s)),
                    cancel_event=cancel_ev, slot_num=slot_num,
                    vault_path=self._vault_path,
                    web_search_enabled=web_on,
                )
                if cancel_ev.is_set():
                    self._q.put(("act", "Cancelled by user."))
                elif ok:
                    ms = int(meta.get("duration_ms") or 0)
                    ws_info = meta.get("web_search") if isinstance(meta, dict) else None
                    ws_note = f" | Web Search: {ws_info['count']} via {ws_info['provider']}" if (ws_info and ws_info.get("count")) else ""
                    self._q.put(("act", f"Done in {ms / 1000:.1f}s ({llm_short}{ws_note})"))
                    self._q.put(("chat", (resp_caption, reply, cur_sig, False)))
                    self._record_console_task_action(
                        work_dir=work_dir, action_type="llm_prompt", agent="Direct Chat",
                        llm_slot=slot_num, llm=llm, command_issued=prompt,
                        payload_json={"mode": "Direct Chat", "context_window": eff_ctx, "prompt": prompt},
                        response_text=reply, response_json=meta, exit_code=0, mode="Act",
                    )
                else:
                    err_fmt = bk.format_cli_error(reply, llm)
                    self._q.put(("chat_err", err_fmt))
                    self._record_console_task_action(
                        work_dir=work_dir, action_type="llm_prompt", agent="Direct Chat",
                        llm_slot=slot_num, llm=llm, command_issued=prompt,
                        payload_json={"mode": "Direct Chat", "context_window": eff_ctx, "prompt": prompt},
                        response_text=err_fmt, response_json=meta, exit_code=1, mode="Act", error_msg=err_fmt,
                    )
            except Exception as ex:
                self._q.put(("chat_err", bk.format_cli_error(str(ex), llm)))
            finally:
                self._chat_busy = False
                self._chat_cancel_ev = None
                self._q.put(("chat_done", ("Direct Chat", work_dir, False)))

        threading.Thread(target=direct_worker, daemon=True).start()

    def _send_simple_chat(self, prompt: str) -> None:
        """Handle Simple Python Chat UI turn (/exit, /clear, or live streaming OpenAI/Gemini completion)."""
        cmd_low = prompt.strip().lower()
        self._set_chat_in_text("")
        if cmd_low in ("/exit", "/quit", "/cline"):
            self.toggle_simple_chat_ui(None)
            return
        if cmd_low == "/clear":
            self._reset_simple_chat_view(cleared=True)
            self._update_send_state(set_activity=False)
            return

        slot = next((x for x in self._llm_slots if int(x.get("slot") or 0) == int(self._simple_chat_slot or 0)), None)
        if slot is None:
            self._append_chat("Error:", "err", "Selected LLM slot is no longer available.")
            self._update_send_state(set_activity=False)
            return

        self._simple_chat_messages.append({"role": "user", "content": prompt})
        msgs_snap = list(self._simple_chat_messages)
        mdl = str(slot.get("model") or "").strip() or "local-model"
        snum = int(slot.get("slot") or 0)
        self._simple_chat_in_think = False
        try:
            self.chat_out.configure(state="normal")
            self.chat_out.insert("end", "\n\u276f You\n", "tui_user_hdr")
            self.chat_out.insert("end", f"{prompt}\n", "tui_user_body")
            self.chat_out.insert("end", f"\n\u25c6 {mdl}\n", "tui_ai_hdr")
            self.chat_out.configure(state="disabled")
            self.chat_out.see("end")
        except tk.TclError:
            pass

        self._chat_busy = True
        cancel_ev = threading.Event()
        self._chat_cancel_ev = cancel_ev
        self._set_btn_state(self.send_btn, "disabled", tip="Disabled while streaming response...")
        self._sync_cancel_clear_btn()
        show_think = bool(self.show_thinking_var.get()) if hasattr(self, "show_thinking_var") else True
        self.activity_var.set(f"Streaming \u00b7 LLM {snum} ({mdl})...")

        def _worker() -> None:
            try:
                ok, full_reply, meta = bk.stream_simple_chat_turn(
                    slot, msgs_snap,
                    temperature=0.7,
                    max_tokens=int(slot.get("max_tokens") or 4096),
                    show_thinking=show_think,
                    on_chunk=lambda tok, is_th: self._q.put(("simple_chat_chunk", (tok, is_th))),
                    on_status=lambda s: self._q.put(("act", s)),
                    cancel_event=cancel_ev,
                    vault_path=self._vault_path,
                )
                self._q.put(("simple_chat_done", (ok, full_reply, meta, cancel_ev.is_set(), snum, mdl)))
            except Exception as ex:
                self._q.put(("simple_chat_done", (False, str(ex), {}, cancel_ev.is_set(), snum, mdl)))
            finally:
                self._chat_busy = False
                self._chat_cancel_ev = None

        threading.Thread(target=_worker, daemon=True, name="simple-chat-ui").start()

    def _send_chat(self) -> None:
        if str(self.send_btn.cget("state")) == "disabled":
            return
        if self._chat_busy or (self._chat_proc and self._chat_proc.poll() is None):
            return
        prompt = self.chat_in.get("1.0", "end").strip()
        if not prompt:
            self.activity_var.set("Type a message in the input box below, then press Send (Enter).")
            return
        if getattr(self, "_simple_chat_active", False):
            self._send_simple_chat(prompt)
            return
        agent = self.agent_var.get()
        cli_agent = self._effective_cli_agent(agent)
        is_direct_chat = (cli_agent == "Direct Chat")
        agent_bin = "" if is_direct_chat else (bk.find_agent_cli(cli_agent) or "")
        if not is_direct_chat and not agent_bin:
            messagebox.showerror(f"{cli_agent} CLI Not Found", f"Install {cli_agent} on the Software tab first.")
            return

        work_dir = self.topic_dir_var.get().strip()
        if not work_dir or not Path(work_dir).is_dir():
            self._led_states["local"] = "red"
            self._append_chat("Error:", "err", f"Project folder '{work_dir}' does not exist. Click 'Browse', 'Open Project', or 'New Project'.")
            self._update_send_state(set_activity=True)
            return

        missing_extra = [f for f in self._extra_folders if not Path(f).is_dir()]
        if missing_extra:
            self._append_chat("Error:", "err", f"Active folder '{missing_extra[0]}' does not exist. Click 'Browse' or 'Remove' in Active Folders & Computers.")
            self._refresh_context_strip()
            return

        target_cols = [v for k, v in self._led_states.items() if k.startswith("t")]
        if target_cols and not all(c == "green" for c in target_cols):
            self._append_chat("Error:", "err", "All configured targets must be reachable and connected (Green) before sending. Check the Computers tab or click 'Check Targets'.")
            self._update_send_state(set_activity=True)
            return

        # Classify intent: actionable tasks run via Cline (reporting Actions Planned / Taken);
        # non-actionable/conversational prompts return the direct LLM response with an explicit source-LLM caption.
        is_actionable, _intent_why = bk.classify_prompt_intent(prompt)
        use_direct_conversational = is_direct_chat or (cli_agent == "Cline" and not is_actionable)

        # Auto Select routing (only when Auto Select is explicitly ON; manual mode stays strictly on the user's LLM)
        selected_nums = set(self.get_selected_llm_slots())
        pool = [s for s in self._llm_slots if int(s["slot"]) in selected_nums]
        active_slot_obj: dict | None = pool[0] if pool else None
        if self._llm_auto_var.get() and self._llm_slot_states and not self._start_hidden:
            min_ctx = bk.estimate_request_context_tokens(prompt, is_cline=(cli_agent == "Cline" and not use_direct_conversational))
            chosen, route_msg = bk.select_auto_llm(
                prompt, pool, self._llm_slot_states, min_context_tokens=min_ctx,
            )
            if not chosen:
                self._append_chat("Error:", "err", route_msg)
                self._update_send_state(set_activity=True)
                return
            try:
                bk.activate_llm_slot(chosen)
                active_slot_obj = chosen
                self._llm_in_use_slot = int(chosen["slot"])
                self._sync_llm_in_use_badges()
                self._audit_event("llm", "auto_route", "ok", {"slot": chosen["slot"], "tier": chosen.get("tier", ""), "model": chosen.get("model", "")})
                self.activity_var.set(route_msg)
            except Exception as ex:
                self._append_chat("Error:", "err", f"Auto Select failed activating {chosen['name']}: {ex}")
                return
        elif not self._llm_auto_var.get():
            if active_slot_obj is None:
                self._append_chat(
                    "Error:", "err",
                    "[Auto Select is OFF] No LLM is selected. Select an online LLM in the Active Project dropdown or enable 'Auto Select'.",
                )
                self._update_send_state(set_activity=True)
                return
            snum_sel = int(active_slot_obj["slot"])
            hm_sel = self._llm_slot_health_mode(snum_sel) if hasattr(self, "_llm_slot_health_mode") else "online"
            if (not active_slot_obj.get("enabled", 1)) or hm_sel != "online":
                st_detail = (self._llm_slot_states.get(snum_sel) or ("", hm_sel))[1] or hm_sel
                self._append_chat(
                    "Error:", "err",
                    f"[Auto Select is OFF] Selected LLM {snum_sel} ({active_slot_obj.get('name', '')} / {active_slot_obj.get('model', '')}) "
                    f"is not ready ({st_detail}). No automatic switch was attempted — start/enable it, select another LLM, or enable 'Auto Select'.",
                )
                self._update_send_state(set_activity=True)
                return
            try:
                if not self._start_hidden:
                    bk.activate_llm_slot(active_slot_obj)
            except Exception as ex:
                self._append_chat("Error:", "err", f"Failed activating {active_slot_obj.get('name', 'LLM')}: {ex}")
                return
            self._llm_in_use_slot = snum_sel
            self._sync_llm_in_use_badges()
        elif active_slot_obj is not None:
            try:
                if not self._start_hidden:
                    bk.activate_llm_slot(active_slot_obj)
            except Exception as ex:
                self._append_chat("Error:", "err", f"Failed activating {active_slot_obj.get('name', 'LLM')}: {ex}")
                return
            self._llm_in_use_slot = int(active_slot_obj["slot"])
            self._sync_llm_in_use_badges()

        # Fast live pre-flight LLM reachability guard (<1.5s) so offline servers fail cleanly
        llm = bk.get_active_llm()
        llm_ok, llm_msg = bk.check_llm_reachable(llm)
        if not llm_ok:
            self._llm_ready = (False, llm_msg)
            self._append_chat("Error:", "err", f"Cannot send to {llm['provider']}/{llm['model']}: {llm_msg}")
            self._update_send_state(set_activity=True)
            return

        slot_num_now = int(active_slot_obj["slot"]) if active_slot_obj else self._llm_in_use_slot
        if active_slot_obj is None and slot_num_now is not None:
            active_slot_obj = next((s for s in self._llm_slots if int(s["slot"]) == int(slot_num_now)), None)
        cfg_ctx = int((active_slot_obj or {}).get("context_window") or 32768)
        live_ctx = bk.get_live_slot_context(slot_num_now) if slot_num_now else 0
        eff_ctx = min(cfg_ctx, live_ctx) if (cfg_ctx > 0 and live_ctx > 0) else (live_ctx or cfg_ctx or 8192)
        eff_max_tok = int((active_slot_obj or {}).get("max_tokens") or 2048)
        if use_direct_conversational:
            llm_caption = bk.format_llm_response_caption(
                cli_agent, slot=active_slot_obj, llm=llm, is_actionable=False,
            )
            self._send_direct_chat(
                prompt, work_dir, llm, slot_num_now, eff_ctx, eff_max_tok,
                slot_obj=active_slot_obj, caption=llm_caption,
            )
            return

        if cli_agent == "Cline":
            try:
                bk.sync_gemini_relay(llm)
            except Exception as ex:
                self._append_chat("Error:", "err", f"Failed to start local Gemini relay: {ex}")
                self.activity_var.set("Error - Local Gemini relay failed to start")
                return

        if cli_agent == "Cline":
            self._sync_cline_session(auto=True)

        cur_sig = self._llm_signature(llm)
        if self._last_llm_sig and cur_sig != self._last_llm_sig and (self._conv_id or self._chat_turns):
            self._llm_switched = True
        new_llm_desc = f"{llm.get('provider', '')}/{llm.get('model', '')}"
        prior_turns = list(self._chat_turns)
        if not prior_turns and self._conv_id:
            sess = bk.get_cline_session(session_id=self._conv_id, cwd=work_dir)
            if sess:
                prior_turns = bk.read_session_turns(sess["messages_path"])
        switched_now = self._llm_switched
        prev_desc = self._prev_llm_desc or "previous LLM"

        self._set_chat_in_text("")
        self._append_chat("You:", "user", prompt)
        self._chat_turns.append(("user", prompt))
        self.mark_task_dirty()
        self._chat_busy = True
        self._chat_cancel_ev = None
        self._set_btn_state(self.send_btn, "disabled", tip="Disabled while an AI request is running.")
        self._sync_cancel_clear_btn()
        self.activity_var.set("Processing request...")

        # Pre-flight oversized-session guard: detach massive Cline sessions before sending to smaller-context models
        use_conv_id = self._conv_id
        pre_reset_conv = False
        if cli_agent == "Cline" and use_conv_id:
            sess_chk = bk.get_cline_session(session_id=use_conv_id, cwd=work_dir)
            if sess_chk and sess_chk.get("messages_path"):
                oversized, est_tok = bk.should_reset_oversized_session(sess_chk["messages_path"], eff_ctx)
                if oversized:
                    use_conv_id = None
                    pre_reset_conv = True
                    self.activity_var.set(
                        f"Session (~{est_tok:,} tokens) exceeds {eff_ctx:,} ctx — starting clean handoff..."
                    )
                    self._audit_event(
                        "llm", "oversized_session_reset", "warn",
                        {"est_tokens": est_tok, "effective_ctx": eff_ctx, "slot": slot_num_now},
                    )

        active_targets = [t for t in bk.load_targets() if int(t.get("slot", 0)) not in self._disabled_target_slots]
        pid_now = self._active_project_db_id()
        try:
            canon_targets = (
                bk.list_project_targets(pid_now, db_path=self._db_path)
                if pid_now is not None
                else bk.list_targets(active_only=True, db_path=self._db_path)
            )
        except Exception:
            canon_targets = []
        active_skills = self._sync_active_skills_and_targets(sync_workspace=not self._start_hidden)
        ctx = bk.build_session_context(
            self.topic_var.get(), work_dir,
            targets=active_targets,
            web_server=self.web_srv_var.get(), database=self.db_var.get(),
            extra_folders=self._extra_folders, project_name=self._project_name,
            task_name=self._task_name, task_dir=self._task_dir,
            canonical_targets=canon_targets, active_skills=active_skills,
            prompt_text=prompt,
        )
        mode_now = self.mode_var.get()
        action_directive = (
            "Respond concisely with 'Actions Planned:' listing the exact steps/commands you plan to run."
            if mode_now == "Plan"
            else "Respond concisely with 'Actions Taken:' (or 'Actions Planned:' if user approval or login is required) followed by the result."
        )
        handoff_chars = max(1500, min(8000, int(eff_ctx * 0.4)))
        handoff = bk.build_llm_handoff_preamble(prior_turns, prev_desc, new_llm_desc, max_chars=handoff_chars) if prior_turns else ""
        if cli_agent == "Cline":
            seeded_prompt = (
                f"{ctx}\n\n{handoff}\n\n{action_directive}\n\nUser request:\n{prompt}"
                if handoff else f"{ctx}\n\n{action_directive}\n\nUser request:\n{prompt}"
            )
        else:
            seeded_prompt = f"{ctx}\n\n{handoff}\n\nUser request:\n{prompt}" if handoff else f"{ctx}\n\nUser request:\n{prompt}"
        # In Cline --json mode we always pass seeded_prompt (never --id, which Cline v3.0.76 rejects in --json mode)
        full_prompt = seeded_prompt if cli_agent == "Cline" else (prompt if use_conv_id else seeded_prompt)
        compact_sys_text = bk.build_cline_compact_system_prompt(
            self.topic_var.get(), work_dir,
            project_name=self._project_name, task_name=self._task_name, mode=mode_now,
        )
        use_compact_sys = compact_sys_text if (cli_agent == "Cline" and 0 < eff_ctx < bk.CLINE_MIN_CONTEXT_TOKENS) else ""

        if cli_agent == "Cline":
            cmd = self._build_cline_cmd(agent_bin, work_dir, llm, full_prompt, None, compact_system=use_compact_sys)
        elif cli_agent == "OpenCode":
            cmd = [agent_bin, "run", full_prompt]
        else:
            cmd = [agent_bin, "--message", full_prompt]

        env = bk.build_portable_cline_env()
        env["SYSADMIN_GUI_APPROVAL"] = "1"
        env.pop("NODE_TLS_REJECT_UNAUTHORIZED", None)
        allow_auto_failover = bool(self._llm_auto_var.get())
        pool_snapshot = [dict(s) for s in pool]
        states_snapshot = dict(self._llm_slot_states)
        active_slot_snapshot = dict(active_slot_obj) if active_slot_obj else None

        def run_once(run_cmd: list[str]) -> tuple[str, str, int, list[str]]:
            final_text = ""
            content_chunks: list[str] = []
            actions_taken: list[str] = []
            cli_error = ""
            plain_lines: list[str] = []
            got_run_result = False
            proc = subprocess.Popen(
                run_cmd, cwd=work_dir, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", env=env, creationflags=bk._NO_WIN,
            )
            self._chat_proc = proc
            assert proc.stdout is not None
            for raw in proc.stdout:
                line = raw.strip()
                if not line:
                    continue
                if cli_agent != "Cline":
                    plain_lines.append(raw.rstrip("\n"))
                    self._q.put(("act", line[:90]))
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                t = obj.get("type", "")
                if t == "agent_event":
                    ev = obj.get("event") or {}
                    et = ev.get("type", "")
                    if et == "iteration_start":
                        self._q.put(("act", f"Thinking (step {ev.get('iteration', 1)})..."))
                    elif "tool" in et:
                        tool = ev.get("toolName") or ev.get("name") or "tool"
                        self._q.put(("act", f"Running {tool}..."))
                        act_line = bk.extract_cline_tool_action(ev)
                        if act_line and (not actions_taken or actions_taken[-1] != act_line):
                            actions_taken.append(act_line)
                    elif et == "content_end" and ev.get("contentType") == "text" and ev.get("text"):
                        content_chunks.append(str(ev["text"]).strip())
                    elif et == "error":
                        err_obj = ev.get("error")
                        cli_error = (err_obj.get("message") if isinstance(err_obj, dict) else str(err_obj or "")) or ev.get("message") or cli_error
                    elif et == "done" and ev.get("text"):
                        final_text = str(ev["text"]).strip()
                elif t == "error":
                    cli_error = str(obj.get("message") or cli_error)
                elif t == "run_result":
                    got_run_result = True
                    if obj.get("finishReason") == "error":
                        cli_error = str(obj.get("text") or cli_error or f"{agent} run failed.")
                    else:
                        if obj.get("text"):
                            final_text = str(obj["text"]).strip()
                        ms = obj.get("durationMs") or 0
                        self._q.put(("act", f"Done in {ms / 1000:.1f}s"))
                    # Break immediately on run_result so inherited --cline-hub-daemon pipe handles never hang stdout/stderr
                    break
            # Prefer clean model reply text when Cline's submit_and_exit wrapper returned only a generic summary
            if content_chunks and (not final_text or final_text.startswith("Submission recorded")):
                final_text = "\n\n".join(c for c in content_chunks if c).strip()
            stderr = ""
            if got_run_result:
                try:
                    rc = proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    rc = 0 if (final_text and not cli_error) else 1
                for stream in (proc.stdout, proc.stderr):
                    try:
                        if stream:
                            stream.close()
                    except Exception:
                        pass
            else:
                stderr = proc.stderr.read().strip() if proc.stderr else ""
                rc = proc.wait()
            if cli_agent != "Cline" and plain_lines:
                final_text = "\n".join(plain_lines)
                self._q.put(("act", f"Completed (exit {rc})"))
            if not cli_error and rc != 0 and not final_text:
                cli_error = stderr or f"{agent} exited with code {rc}"
            return final_text, cli_error, rc, actions_taken

        def worker():
            reset_conv = pre_reset_conv
            eff_llm = dict(llm)
            eff_slot = dict(active_slot_snapshot) if active_slot_snapshot else None
            eff_sig = cur_sig
            try:
                final_text, cli_error, _rc, actions_taken = run_once(cmd)
                ov = bk.parse_context_overflow_error(cli_error) if (cli_error and cli_agent == "Cline") else None
                # If a server overflows without compact -s (e.g. live_ctx wasn't cached yet), retry once with compact -s
                if cli_error and cli_agent == "Cline" and ov is not None and not use_compact_sys:
                    self._q.put(("act", "Server context limit reached — retrying with compact system prompt (-s)..."))
                    short_prompt = f"{ctx}\n\n{action_directive}\n\nUser request:\n{prompt}"
                    compact_cmd = self._build_cline_cmd(agent_bin, work_dir, eff_llm, short_prompt, None, compact_system=compact_sys_text)
                    final_text, cli_error, _rc, actions_taken = run_once(compact_cmd)
                    reset_conv = True
                    ov = bk.parse_context_overflow_error(cli_error) if cli_error else None
                # If still overflowing, failover to a larger-context Green slot in Auto/pool mode
                if cli_error and cli_agent == "Cline" and ov is not None and allow_auto_failover:
                    req_tok, avail_tok = ov
                    need_ctx = max(bk.CLINE_MIN_CONTEXT_TOKENS, req_tok + 4096)
                    alt_pool = [s for s in pool_snapshot if int(s["slot"]) != (slot_num_now or -1)]
                    alt_slot, _alt_msg = bk.select_auto_llm(
                        prompt, alt_pool, states_snapshot, min_context_tokens=need_ctx,
                    )
                    if alt_slot and bk._effective_slot_context(alt_slot) >= need_ctx:
                        try:
                            self._q.put(("act", f"Server ctx ({avail_tok or eff_ctx:,}) too small — failing over to {alt_slot['name']}..."))
                            eff_llm = bk.activate_llm_slot(alt_slot)
                            eff_slot = dict(alt_slot)
                            bk.sync_gemini_relay(eff_llm)
                            eff_sig = self._llm_signature(eff_llm)
                            self._llm_in_use_slot = int(alt_slot["slot"])
                            fo_cmd = self._build_cline_cmd(agent_bin, work_dir, eff_llm, seeded_prompt, None)
                            final_text, cli_error, _rc, actions_taken = run_once(fo_cmd)
                            reset_conv = True
                        except Exception:
                            pass
                if cli_error:
                    err_fmt = bk.format_cli_error(cli_error, eff_llm)
                    self._q.put(("chat_err", err_fmt))
                    self._record_console_task_action(
                        work_dir=work_dir, action_type="cline_tool" if cli_agent == "Cline" else "command",
                        agent=cli_agent, llm_slot=(int(eff_slot["slot"]) if (eff_slot and eff_slot.get("slot")) else slot_num_now),
                        llm=eff_llm, command_issued=prompt,
                        payload_json={"agent": cli_agent, "mode": mode_now, "actions_taken": actions_taken},
                        response_text=err_fmt, response_json={"exit_code": _rc, "ok": False, "error": err_fmt},
                        exit_code=_rc or 1, mode=mode_now, error_msg=err_fmt,
                    )
                elif final_text:
                    display_body = (
                        bk.format_cline_action_response(final_text, actions_taken, mode=mode_now)
                        if cli_agent == "Cline" else final_text
                    )
                    resp_hdr = bk.format_llm_response_caption(
                        cli_agent, slot=eff_slot, llm=eff_llm, is_actionable=True, mode=mode_now,
                    )
                    self._q.put(("chat", (resp_hdr, display_body, eff_sig, reset_conv)))
                    self._record_console_task_action(
                        work_dir=work_dir, action_type="cline_tool" if cli_agent == "Cline" else "command",
                        agent=cli_agent, llm_slot=(int(eff_slot["slot"]) if (eff_slot and eff_slot.get("slot")) else slot_num_now),
                        llm=eff_llm, command_issued=prompt,
                        payload_json={"agent": cli_agent, "mode": mode_now, "actions_taken": actions_taken},
                        response_text=display_body, response_json={"exit_code": _rc, "ok": True, "actions_taken": actions_taken},
                        exit_code=_rc, mode=mode_now,
                    )
            except Exception as ex:
                self._q.put(("chat_err", bk.format_cli_error(str(ex), eff_llm)))
            finally:
                self._chat_proc = None
                self._chat_busy = False
                self._chat_cancel_ev = None
                self._q.put(("chat_done", (cli_agent, work_dir, reset_conv)))

        threading.Thread(target=worker, daemon=True).start()

    def _poll_queue(self) -> None:
        self._poll_queue_job = None
        if getattr(self, "_closing", False):
            return
        try:
            while True:
                kind, payload = self._q.get_nowait()
                if kind == "log":
                    pass
                elif kind == "connected":
                    sf, entry = payload
                    sf.pass_var.set("")
                    sf.alias_var.set(entry["alias"])
                    sf.conn_btn.configure(state="normal")
                    self._disabled_target_slots.discard(int(entry.get("slot") or sf.slot))
                    try:
                        bk.sync_connected_computer_to_targets_db(
                            entry, project_id=self._active_project_db_id(), db_path=self._db_path,
                        )
                    except Exception:
                        pass
                    self._refresh_slot_headers()
                    self._refresh_projects_tree(sync_disk=False)
                elif kind == "conn_err":
                    sf, msg = payload
                    sf.conn_btn.configure(state="normal")
                    sf.status_var.set("Failed")
                    self._log(f"[FAIL] Target {sf.slot}: {msg}")
                elif kind == "act":
                    self._trace.append(payload)
                    self.activity_var.set(payload)
                elif kind == "app_update_checked":
                    res_u, manual_u = payload
                    self._apply_app_update_result(res_u, manual=bool(manual_u))
                elif kind == "chat":
                    ag_name, body, sig, _reset = payload
                    self._chat_turns.append(("assistant", body))
                    self._last_llm_sig = sig
                    self._llm_switched = False
                    hdr_txt = ag_name if str(ag_name).endswith(":") else f"{ag_name}:"
                    self._append_chat(hdr_txt, "cline", body)
                    self.mark_task_dirty()
                elif kind == "chat_ui_exit":
                    if getattr(self, "_simple_chat_active", False):
                        self.toggle_simple_chat_ui(None)
                elif kind == "simple_chat_chunk":
                    tok, is_th = payload
                    try:
                        self.chat_out.configure(state="normal")
                        if is_th:
                            if not getattr(self, "_simple_chat_in_think", False):
                                self._simple_chat_in_think = True
                                self.chat_out.insert("end", "\u25cc Thinking: ", "tui_think")
                            self.chat_out.insert("end", str(tok), "tui_think")
                        else:
                            if getattr(self, "_simple_chat_in_think", False):
                                self._simple_chat_in_think = False
                                self.chat_out.insert("end", "\n", "tui_think")
                            self.chat_out.insert("end", str(tok), "tui_ai_body")
                        self.chat_out.configure(state="disabled")
                        self.chat_out.see("end")
                    except tk.TclError:
                        pass
                elif kind == "simple_chat_done":
                    ok_sc, reply_sc, meta_sc, was_cancel, snum_sc, mdl_sc = payload
                    self._simple_chat_in_think = False
                    ms_sc = int((meta_sc or {}).get("duration_ms") or 0)
                    try:
                        self.chat_out.configure(state="normal")
                        if was_cancel:
                            self.chat_out.insert("end", "\n[Cancelled]\n", "tui_err")
                        elif ok_sc:
                            self.chat_out.insert("end", f"\n\u2713 {ms_sc / 1000:.1f}s \u00b7 LLM {snum_sc} ({mdl_sc})\n", "tui_done")
                            self._simple_chat_messages.append({"role": "assistant", "content": str(reply_sc)})
                        else:
                            self.chat_out.insert("end", f"\n\u2717 Error: {reply_sc}\n", "tui_err")
                        self.chat_out.configure(state="disabled")
                        self.chat_out.see("end")
                    except tk.TclError:
                        pass
                    if was_cancel:
                        self.activity_var.set("Chat UI \u2014 Cancelled.")
                    elif ok_sc:
                        self.activity_var.set(f"Ready \u00b7 {ms_sc / 1000:.1f}s \u00b7 LLM {snum_sc} ({mdl_sc})")
                    else:
                        self.activity_var.set(f"Chat UI error: {str(reply_sc)[:160]}")
                        self._auto_record_issue("chat_ui_error", str(reply_sc), extra={"slot": snum_sc, "model": mdl_sc})
                    self._update_send_state(set_activity=False)
                elif kind == "chat_err":
                    self._append_chat("Error:", "err", payload)
                    if not self._start_hidden or self._log_dir is not None:
                        bk.log_error(
                            "console_chat_err", str(payload),
                            context={"failed_slot": self._llm_in_use_slot, "agent": self.agent_var.get()},
                            log_dir=self._log_dir,
                        )
                    self._auto_record_issue("console_chat_error", str(payload), extra={"failed_slot": self._llm_in_use_slot, "agent": self.agent_var.get()})
                    self.activity_var.set("Error - Running LLM health check & auto-diagnosis...")
                    self._trigger_post_error_health_and_diagnosis(str(payload), self._llm_in_use_slot)
                elif kind == "diag_health":
                    f_slot, probed_map, hc_line = payload
                    if self._llm_auto_var.get() and f_slot is not None and (probed_map.get(f_slot) or ("red", ""))[0] == "red":
                        self._llm_in_use_slot = None
                        self._sync_llm_in_use_badges()
                    self._append_chat("Health Check:", "diag", hc_line)
                    self.activity_var.set("Health check complete — diagnosing error...")
                elif kind == "auto_diag":
                    if isinstance(payload, dict) and payload.get("ok"):
                        hdr = f"Auto-Diagnosis ({payload.get('name', 'LLM')} / {payload.get('model', '')}):"
                        self._append_chat(hdr, "diag", payload.get("diagnosis", ""))
                        self.activity_var.set("Error logged & diagnosed - See Response pane / System Admin")
                    elif isinstance(payload, dict) and payload.get("reason"):
                        self._append_chat("Auto-Diagnosis:", "diag", payload["reason"])
                        self.activity_var.set("Error logged - See System Admin logs")
                    pass
                elif kind == "chat_done":
                    if isinstance(payload, tuple) and payload[0] == "Cline":
                        reset_conv = len(payload) > 2 and bool(payload[2])
                        lookup_id = None if reset_conv else self._conv_id
                        sess = bk.get_cline_session(session_id=lookup_id, cwd=payload[1])
                        if sess:
                            self._conv_id = sess["session_id"]
                            self._synced_stamp = f"{sess['session_id']}|{sess['updated_at']}"
                    self._update_send_state(set_activity=False)
                elif kind == "llm_ready":
                    self._llm_ready = payload
                    self._sync_llm_ready_from_slot_states()
                    self._update_send_state()
                elif kind == "llm_slots_probe":
                    self._llm_probe_in_flight = False
                    lan_running_map: dict[int, list[str]] = {}
                    if isinstance(payload, tuple) and len(payload) == 3 and isinstance(payload[0], int) and isinstance(payload[1], dict):
                        probe_gen, raw_states, lan_running_map = payload[0], payload[1], dict(payload[2] or {})
                    elif isinstance(payload, tuple) and len(payload) == 2 and isinstance(payload[0], int) and isinstance(payload[1], dict):
                        probe_gen, raw_states = payload
                    else:
                        probe_gen, raw_states = self._llm_probe_gen, dict(payload)
                    if probe_gen < self._llm_probe_gen:
                        if not self._start_hidden:
                            self._probe_all_llm_slots(force=True)
                        continue
                    prev_states = dict(self._llm_slot_states)
                    by_slot_live = {int(s["slot"]): s for s in self._llm_slots}
                    merged_states: dict[int, tuple[str, str]] = dict(prev_states)
                    local_busy_now = str(getattr(self, "_local_llm_toggle_busy", "") or "")
                    local_verify_resolved = False
                    for snum, (sc, sm) in raw_states.items():
                        if local_busy_now and self._is_local_llm_slot(int(snum)):
                            sm_low_v = (sm or "").lower()
                            if local_busy_now in ("starting", "stopping"):
                                merged_states[int(snum)] = prev_states.get(int(snum), ("amber", "Starting LocalLLM..."))
                                continue
                            if local_busy_now == "verifying":
                                if sc == "green":
                                    self._local_llm_toggle_busy = ""
                                    local_verify_resolved = True
                                    merged_states[int(snum)] = (sc, sm)
                                    if str(getattr(self, "_thinking_state", {}).get("phase") or "") == "local_llm_starting":
                                        self._update_thinking_progress({"phase": "done"})
                                    continue
                                if any(k in sm_low_v for k in ("loading", "starting", "warming")):
                                    merged_states[int(snum)] = ("amber", "Starting LocalLLM...")
                                    self._llm_probe_pending = True
                                    continue
                                if sc == "red" and any(k in sm_low_v for k in ("unreachable", "offline", "off-line")) and not bk.is_model_load_memory_error(sm):
                                    _root_chk = Path((self.port_dir_v.get().strip() if hasattr(self, "port_dir_v") else "") or str(IDE_ROOT))
                                    if pllm.is_portable_llm_process_alive(_root_chk):
                                        merged_states[int(snum)] = ("amber", "Starting LocalLLM...")
                                        self._llm_probe_pending = True
                                        continue
                                # Genuine startup/model failure preventing transition to Active (Green)
                                self._local_llm_toggle_busy = ""
                                local_verify_resolved = True
                                merged_states[int(snum)] = (sc, sm)
                                if str(getattr(self, "_thinking_state", {}).get("phase") or "") == "local_llm_starting":
                                    self._update_thinking_progress({"phase": "done"})
                                continue
                        s_live = by_slot_live.get(int(snum))
                        sm_low = (sm or "").lower()
                        is_off_or_model_msg = (
                            (sc == "red" and any(k in sm_low for k in ("offline", "off-line", "unreachable", "no internet", "blank")))
                            or (sc == "amber" and any(k in sm_low for k in ("model", "not loaded", "not configured", "api key")))
                        )
                        if s_live and not s_live.get("enabled", 1):
                            merged_states[int(snum)] = (sc, sm) if is_off_or_model_msg else ("gray", "Disabled")
                        elif s_live and s_live.get("enabled", 1) and "disabled" in sm_low:
                            merged_states[int(snum)] = ("gray", "Checking, please wait...")
                            self._llm_probe_pending = True
                        else:
                            merged_states[int(snum)] = (sc, sm)
                    any_loading_now = any(
                        st_c == "amber" and any(k in (st_m or "").lower() for k in ("loading", "warming"))
                        for st_c, st_m in merged_states.values()
                    )
                    if any_loading_now:
                        self._llm_probe_pending = True
                    if self._llm_probe_applied_once and merged_states == prev_states and (not local_verify_resolved):
                        for s in self._llm_slots:
                            self._sync_llm_chat_link(int(s["slot"]), s)
                        for sn_l, rm_l in lan_running_map.items():
                            if not self._start_hidden:
                                self.after(150, lambda n=int(sn_l), rm=list(rm_l): self._maybe_offer_lan_running_model_switch(n, rm))
                        if self._llm_probe_pending and not self._start_hidden:
                            self._llm_probe_pending = False
                            delay_ms = (
                                2000 if str(getattr(self, "_local_llm_toggle_busy", "") or "") == "verifying"
                                else (3000 if any_loading_now else 200)
                            )
                            self.after(delay_ms, self._probe_all_llm_slots)
                        continue
                    came_online = any(
                        prev_states.get(sn, ("red", ""))[0] != "green" and st[0] == "green"
                        for sn, st in merged_states.items()
                    )
                    self._llm_slot_states = merged_states
                    self._log_llm_statuses("health_probe", prev_states=prev_states)
                    for sn_chk, (st_c, st_m) in merged_states.items():
                        if st_c == "red" and (not self._start_hidden) and bk.is_model_load_memory_error(st_m):
                            self._maybe_offer_compatible_local_model(int(sn_chk), str(st_m))
                        elif st_c == "green" and prev_states.get(sn_chk, ("red", ""))[0] != "green" and self._is_local_llm_slot(int(sn_chk)):
                            self._schedule_local_kv_prewarm(delay_ms=1200)
                        elif int(sn_chk) in lan_running_map and not self._start_hidden:
                            self.after(150, lambda n=int(sn_chk), rm=list(lan_running_map[int(sn_chk)]): self._maybe_offer_lan_running_model_switch(n, rm))
                    for s in self._llm_slots:
                        self._sync_llm_chat_link(int(s["slot"]), s)
                    self._llm_probe_applied_once = True
                    self._llm_ui_update_count = getattr(self, "_llm_ui_update_count", 0) + 1
                    selected_nums = set(self.get_selected_llm_slots())
                    is_manual = not self._llm_auto_var.get()
                    # Update existing LLM indicator rows & Console ToggleSwitches in-place; snap Active Model to first online & reachable LLM
                    if not getattr(self, "_chat_busy", False):
                        self._llm_in_use_slot = None
                    in_use_slot = self._resolve_in_use_llm_slot()
                    for s in self._llm_slots:
                        snum = int(s["slot"])
                        rkey = f"llm_{snum}"
                        d = self._compute_llm_slot_display(
                            s, selected_nums=selected_nums, is_manual=is_manual,
                            in_use_slot=in_use_slot, disabled_suffix="Off",
                        )
                        con_sw = getattr(self, "_console_llm_toggle_switches", {}).get(snum)
                        if con_sw is not None:
                            self._style_llm_toggle_widget(con_sw, snum, d["is_on"], offline=d["is_off"], health_mode=d["hmode"])
                        if rkey in self._led_rows:
                            cv, oval, lbl = self._led_rows[rkey]
                            self._set_led_row_visual(
                                cv, oval, lbl, BRAG_DOT_HEX.get(d["col"], "#9aa5b1"),
                                d["row_txt"], active=d["active"], muted=d["muted"],
                            )
                            if not d["muted"]:
                                self._hover_tips[lbl] = d["tip_txt"]
                                self._hover_tips[cv] = d["tip_txt"]
                    avail_sig = tuple(
                        (int(s["slot"]), bool(s.get("enabled", 1)), self._llm_slot_health_mode(int(s["slot"])), str(s.get("model") or "").strip())
                        for s in sorted(self._llm_slots, key=lambda x: int(x["slot"]))
                    )
                    if avail_sig != self._llm_menu_avail_sig:
                        self._llm_menu_avail_sig = avail_sig
                        self._refresh_llm_dropdown()
                    if came_online and getattr(self, "_auto_router", None) is not None:
                        try:
                            self._auto_router.reset_cooldowns()
                        except Exception:
                            pass
                    self._sync_llm_ready_from_slot_states()
                    self._refresh_ctx_header_summary()
                    self._update_send_state(set_activity=False)
                    self._sync_console_toolbar_visibility()
                    if self._llm_probe_pending and not self._start_hidden:
                        self._llm_probe_pending = False
                        delay_ms = 2000 if str(getattr(self, "_local_llm_toggle_busy", "") or "") == "verifying" else 200
                        self.after(delay_ms, self._probe_all_llm_slots)
                elif kind == "portable_llm_startup":
                    snum_s, code, msg = payload if (isinstance(payload, tuple) and len(payload) == 3) else (None, payload[0], payload[1])
                    self._audit_event("llm", "startup_local_llm", "ok" if code != "error" else "warn", {"state": code})
                    if snum_s is not None and code in ("started", "already_running"):
                        self._llm_probe_gen += 1
                        bk.invalidate_slot_inference_cache(int(snum_s))
                        # Stay in Amber 'Starting...' during verification — never flash Red 'Offline' before Active (Green)
                        self._local_llm_toggle_busy = "verifying"
                        verify_st = ("amber", "Starting LocalLLM...")
                        self._llm_slot_states[int(snum_s)] = verify_st
                        self._update_thinking_progress({"phase": "local_llm_starting", "message": "LocalLLM Starting..."})
                        if not self._slot_is_enabled(int(snum_s)):
                            if int(snum_s) in self._llm_menu_en_vars:
                                self._llm_menu_en_vars[int(snum_s)].set(True)
                            self._persist_llm_slot_enabled(int(snum_s), True, preserve_state=verify_st, trigger_probe=False)
                        if getattr(self, "_auto_router", None) is not None:
                            try:
                                self._auto_router.reset_cooldowns()
                            except Exception:
                                pass
                        self._refresh_context_strip()
                        self._refresh_llm_dropdown()
                        self._style_llm_toggle(int(snum_s))
                        self._log_llm_statuses(f"portable_llm_startup_{code}")
                        self._sync_embedded_cline_llm(restart_if_running=False)
                        if hasattr(self, "activity_var"):
                            self.activity_var.set(f"LocalLLM starting — verifying model ({msg})...")
                    else:
                        self._local_llm_toggle_busy = ""
                        if str(getattr(self, "_thinking_state", {}).get("phase") or "") == "local_llm_starting":
                            self._update_thinking_progress({"phase": "done"})
                        if snum_s is not None:
                            if code == "error":
                                short_err = str(msg or "Unknown error").replace("\n", " ").strip()[:240]
                                self._llm_slot_states[int(snum_s)] = ("red", f"Offline: {short_err}")
                                self._auto_record_issue("local_llm_startup_error", short_err, extra={"slot": int(snum_s)})
                            self._refresh_context_strip()
                            self._style_llm_toggle(int(snum_s))
                            self._log_llm_statuses(f"portable_llm_startup_{code}")
                            if code == "error" and (not self._start_hidden):
                                self._maybe_offer_compatible_local_model(int(snum_s), str(msg))
                    if not self._start_hidden:
                        self._probe_all_llm_slots(force=True)
                elif kind == "local_llm_toggle_done":
                    snum_t, action_t, ok_t, msg_t = payload
                    bk.invalidate_slot_inference_cache(int(snum_t))
                    final_msg = ""
                    if ok_t and action_t == "started":
                        self._llm_probe_gen += 1
                        self._started_portable_llm = True
                        try:
                            bk.set_app_kv("local_llm_user_stopped", "0", db_path=self._db_path)
                        except Exception:
                            pass
                        # Keep Amber 'Starting...' until probe confirms Active (Green) or fails
                        self._local_llm_toggle_busy = "verifying"
                        verify_state = ("amber", "Starting LocalLLM...")
                        self._llm_slot_states[int(snum_t)] = verify_state
                        self._update_thinking_progress({"phase": "local_llm_starting", "message": "LocalLLM Starting..."})
                        if int(snum_t) in self._llm_menu_en_vars:
                            self._llm_menu_en_vars[int(snum_t)].set(True)
                        self._persist_llm_slot_enabled(
                            int(snum_t), True, preserve_state=verify_state, trigger_probe=False,
                        )
                        self._style_llm_toggle(int(snum_t))
                        final_msg = f"LocalLLM starting — verifying model ({msg_t})..."
                    elif ok_t and action_t == "stopped":
                        self._local_llm_toggle_busy = ""
                        if str(getattr(self, "_thinking_state", {}).get("phase") or "") == "local_llm_starting":
                            self._update_thinking_progress({"phase": "done"})
                        self._started_portable_llm = False
                        try:
                            bk.set_app_kv("local_llm_user_stopped", "1", db_path=self._db_path)
                        except Exception:
                            pass
                        stopped_state = ("red", "Offline (stopped)")
                        self._llm_slot_states[int(snum_t)] = stopped_state
                        if int(snum_t) in self._llm_menu_en_vars:
                            self._llm_menu_en_vars[int(snum_t)].set(False)
                        self._persist_llm_slot_enabled(
                            int(snum_t), False, preserve_state=stopped_state, trigger_probe=False,
                        )
                        final_msg = "LocalLLM server stopped. Toggle switch to start it again."
                        self._refresh_context_strip()
                        self._refresh_llm_dropdown()
                        self._style_llm_toggle(int(snum_t))
                    else:
                        self._local_llm_toggle_busy = ""
                        if str(getattr(self, "_thinking_state", {}).get("phase") or "") == "local_llm_starting":
                            self._update_thinking_progress({"phase": "done"})
                        short_err = str(msg_t or "Unknown error").replace("\n", " ").strip()[:240]
                        self._llm_slot_states[int(snum_t)] = ("red", f"Offline: {short_err}")
                        final_msg = f"LocalLLM error: {short_err}"
                        self._auto_record_issue("local_llm_toggle_error", short_err, extra={"slot": int(snum_t), "action": action_t})
                        self._refresh_context_strip()
                        self._refresh_llm_dropdown()
                        self._style_llm_toggle(int(snum_t))
                    self._sync_embedded_cline_llm(restart_if_running=False)
                    self._log_llm_statuses(f"local_llm_toggle_{action_t}_{'ok' if ok_t else 'err'}")
                    if final_msg:
                        self.activity_var.set(final_msg)
                        self.help_var.set(final_msg)
                    if (not ok_t) and (not self._start_hidden):
                        if not self._maybe_offer_compatible_local_model(int(snum_t), str(msg_t)):
                            messagebox.showerror("LocalLLM Server Error", str(msg_t), parent=self)
                    if ok_t and action_t == "started" and (not self._start_hidden):
                        self._probe_all_llm_slots(force=True)
                elif kind == "thinking_progress":
                    self._update_thinking_progress(payload if isinstance(payload, dict) else {"phase": "done"})
                elif kind == "llm_slot_single_probe":
                    snum, (st_col, st_msg), scfg = payload
                    self._llm_slot_states[int(snum)] = (st_col, st_msg)
                    self._style_llm_toggle(int(snum))
                    self._sync_composer_llm_readiness()
                    if st_col == "red" and (not self._start_hidden) and bk.is_model_load_memory_error(st_msg):
                        self._maybe_offer_compatible_local_model(int(snum), str(st_msg))
                    elif st_col == "green" and self._is_local_llm_slot(int(snum)):
                        self._schedule_local_kv_prewarm(delay_ms=1200)
                    rkey = f"llm_{int(snum)}"
                    selected_nums = set(self.get_selected_llm_slots())
                    is_manual = not self._llm_auto_var.get()
                    in_use_slot = self._resolve_in_use_llm_slot()
                    if st_col in ("green", "amber", "red") and int(snum) in selected_nums:
                        self._led_states[rkey] = st_col
                    if rkey in self._led_rows:
                        cv, oval, lbl = self._led_rows[rkey]
                        is_active = (int(snum) == in_use_slot)
                        self._set_led_row_visual(
                            cv, oval, lbl, BRAG_DOT_HEX.get(st_col, "#9aa5b1"),
                            self._format_llm_row_text(scfg, st_col, st_msg, is_active, is_manual, selected_nums),
                            active=is_active, muted=False,
                        )
                        self._hover_tips[lbl] = f"LLM {snum} ({st_col.upper()}{' | Active Model' if is_active else ''}): {st_msg}"
                        self._hover_tips[cv] = f"LLM {snum} ({st_col.upper()}{' | Active Model' if is_active else ''}): {st_msg}"
                    if not getattr(self, "_chat_busy", False):
                        self._llm_in_use_slot = None
                    self._sync_llm_in_use_badges()
                    self._sync_llm_ready_from_slot_states()
                    self._refresh_llm_dropdown()
                    self._update_send_state(set_activity=False)
                    self._sync_console_toolbar_visibility()
                    self._sync_verify_plan_btn()
                elif kind == "cloud_plan_review":
                    self._show_cloud_plan_review_card(payload if isinstance(payload, dict) else {})
                elif kind in ("llm_known_servers", "llm_known_servers_scan"):
                    self._known_llm_servers = list(payload or [])
                elif kind == "cline_console_error":
                    err_line, err_log_p = payload if isinstance(payload, tuple) else (str(payload or ""), "")
                    if err_line:
                        self._audit_event("cline", "cline_console_error", "error", {"error": err_line[:320], "log_file": str(err_log_p or "")})
                        self._auto_record_issue(
                            "cline_console_error",
                            str(err_line),
                            extra={"log_file": str(err_log_p or ""), "source_view": "embedded_cline_tui"},
                        )
                elif kind == "auto_route_exchange":
                    rec = payload if isinstance(payload, dict) else {}
                    if hasattr(self, "cline_embed") and self.cline_embed is not None:
                        try:
                            self.cline_embed.record_llm_exchange(rec)
                            if not rec.get("ok"):
                                self.cline_embed.flush_active_screen_log(delay_sec=0.8)
                        except Exception:
                            pass
                    if (not rec.get("ok")) and (not self._start_hidden or self._log_dir is not None):
                        req_m = rec.get("request") if isinstance(rec.get("request"), dict) else {}
                        ar_det = {
                            "slot": rec.get("slot"), "name": rec.get("name"), "model": rec.get("model"),
                            "status": rec.get("status"), "reason": str(rec.get("reason") or "")[:240],
                            "error": str(rec.get("error_body") or "")[:320],
                            "ctx_len": int(req_m.get("est_tokens") or 0),
                            "elapsed_ms": int(rec.get("elapsed_ms") or 0),
                        }
                        self._audit_event("llm", "auto_route_failure", "error", ar_det)
                        if int(rec.get("status") or 0) != 409:
                            ar_err_s = ar_det["error"] or f"HTTP {ar_det['status']}"
                            self._auto_record_issue(
                                "auto_route_failure",
                                f"{ar_det['reason'] or 'LLM request failed'} ({ar_err_s})",
                                extra=ar_det,
                            )
                elif kind == "confirm_llm_switch":
                    req_sw, ev_sw, ch_sw, tout_sw, tok_sw = payload
                    tok_sw[0] = self._show_auto_router_switch_dialog(req_sw, ev_sw, ch_sw, timeout_sec=tout_sw)
                elif kind == "confirm_loop_stop":
                    info_lp, ev_lp, ans_lp, tout_lp, tok_lp = payload
                    tok_lp[0] = self._show_thinking_loop_dialog(info_lp, ev_lp, ans_lp, timeout_sec=tout_lp)
                elif kind == "dismiss_modal":
                    tok_d = int(payload[0] if isinstance(payload, list) and payload else (payload or 0))
                    dismiss_fn = (getattr(self, "_active_modal_dialogs", None) or {}).get(tok_d)
                    if callable(dismiss_fn):
                        try:
                            dismiss_fn()
                        except Exception:
                            pass
                elif kind == "audit_event":
                    cat_a, act_a, st_a, det_a = payload
                    self._audit_event(cat_a, act_a, status=st_a, details=det_a)
                elif kind == "new_cline_session":
                    try:
                        self.after(50, self._new_cline_session)
                    except Exception:
                        pass
                elif kind == "auto_route_hit":
                    info = payload if isinstance(payload, dict) else {}
                    snum = int(info.get("slot") or 0)
                    if snum:
                        self._llm_in_use_slot = snum
                        self._sync_llm_in_use_badges()
                    msg = (
                        f"Auto-Routed -> LLM {snum} ({info.get('name', '')} / {info.get('model', '')}): "
                        f"{info.get('reason', '')}"
                    )
                    self.activity_var.set(msg)
                    if hasattr(self, "help_var"):
                        self.help_var.set(msg)
                    if not self._start_hidden or self._log_dir is not None:
                        self._audit_event("llm", "auto_route", "ok", {
                            "slot": snum, "tier": info.get("tier"), "model": info.get("model"),
                            "reason": info.get("reason"), "ctx_len": int(info.get("est_tokens") or 0),
                            "failed_over": bool(info.get("failed_over")),
                        })
        except queue.Empty:
            pass
        if not getattr(self, "_closing", False):
            try:
                self._poll_queue_job = self.after(100, self._poll_queue)
            except tk.TclError:
                pass


def main() -> None:
    _hp.mark_current_meipass()
    atexit.register(_hp.cleanup_temp_artifacts)
    parser = argparse.ArgumentParser(description="AI Primer Agent")
    parser.add_argument("--topic", default="", help="Initial platform/topic")
    parser.add_argument("--work-dir", default="", help="Override initial working / active project folder")
    parser.add_argument("--setup", action="store_true", help="Open the built-in First-Run Setup Wizard")
    parser.add_argument("--skip-setup", action="store_true", help="Skip automatic first-run setup check")
    parser.add_argument("--post-upgrade", action="store_true", help="Refresh bundled support files after self-upgrade")
    parser.add_argument("--smoke-test", action="store_true", help="Initialize headless, verify UI/templates, and exit cleanly")
    parser.add_argument("--smoke-out", default="", help="Optional output file path for --smoke-test status")
    args, _unknown = parser.parse_known_args()

    # When launched via a Windows .lnk shortcut, make the folder storing the shortcut the working folder (process CWD + Active Project)
    launch_work_dir = ""
    if str(args.work_dir or "").strip():
        _wd_p = Path(str(args.work_dir).strip()).expanduser()
        if _wd_p.is_dir():
            launch_work_dir = str(_wd_p.resolve())
    if not launch_work_dir:
        _sc_dir = _hp.get_launch_shortcut_dir()
        if _sc_dir is not None and _sc_dir.is_dir():
            launch_work_dir = str(_sc_dir.resolve())
    if launch_work_dir:
        try:
            os.chdir(launch_work_dir)
        except OSError:
            pass

    upgraded_banner = ""
    if args.post_upgrade and not args.smoke_test:
        try:
            app_upd.run_post_upgrade_refresh(_hp.get_install_root())
            upgraded_banner = f"Upgraded to AI Primer Agent v{app_upd.APP_VERSION} successfully."
        except Exception:
            pass

    is_setup_exe = _hp.is_frozen() and Path(sys.executable).stem.lower().endswith("_setup")
    if is_setup_exe or args.setup:
        import ui_views as setup_wiz
        rc = setup_wiz.run_setup_wizard(sys.argv[1:], return_to_app_on_complete=(not args.smoke_test))
        if rc != setup_wiz.SETUP_COMPLETE_IN_PLACE_RC:
            raise SystemExit(rc)
    elif (not args.smoke_test) and (not args.skip_setup):
        import ui_views as setup_wiz
        if setup_wiz.needs_first_run_setup(IDE_ROOT):
            rc = setup_wiz.run_setup_wizard(sys.argv[1:], return_to_app_on_complete=True)
            if rc != setup_wiz.SETUP_COMPLETE_IN_PLACE_RC:
                raise SystemExit(rc)

    if args.smoke_test:
        app = DevSysAdminHubApp(
            initial_topic=args.topic or "IT Services",
            explicit_topic=bool(args.topic),
            start_hidden=True,
            initial_work_dir=launch_work_dir,
        )
        try:
            app.update_idletasks()
            tpl_ok = (bk.TEMPLATES_ROOT / "_Common").is_dir()
            hw_sm = pllm.detect_host_hardware(IDE_ROOT)
            lexe = pllm.llama_server_exe(IDE_ROOT)
            lflags = pllm._detect_llama_server_flags(lexe) if lexe.is_file() else set()
            sc_part = (
                f" install_root={_hp.get_install_root()} work_dir={app.topic_dir_var.get()} cwd={os.getcwd()}"
                f" db={_hp.get_default_db_path()} cline_data={_hp.get_portable_cline_data_dir()}"
                f" local_llm={pllm.portable_llm_dir(IDE_ROOT)}"
            ) if launch_work_dir else ""
            info = (
                f"SMOKE_OK frozen={_hp.is_frozen()} app_root={IDE_ROOT} "
                f"tab_bar=False templates_ok={tpl_ok} sw_items={len(inst.CATALOG)} "
                f"gpus={len(hw_sm.get('gpus') or [])} primary_gpu={hw_sm.get('gpu_name', 'CPU')}({hw_sm.get('vram_total_gb', 0)}GB) "
                f"llama_flags={len(lflags)}{sc_part}"
            )
            if args.smoke_out:
                Path(args.smoke_out).write_text(info + "\n", encoding="utf-8")
            else:
                print(info)
        finally:
            try:
                app._on_close()
            except Exception:
                try:
                    app.destroy()
                except Exception:
                    pass
        return
    explicit = bool(args.topic)
    app = DevSysAdminHubApp(
        initial_topic=args.topic or "IT Services",
        explicit_topic=explicit,
        initial_work_dir=launch_work_dir,
    )
    if upgraded_banner:
        app.help_var.set(upgraded_banner)
        if hasattr(app, "activity_var"):
            app.activity_var.set(upgraded_banner)
    app.mainloop()


if __name__ == "__main__":
    main()

