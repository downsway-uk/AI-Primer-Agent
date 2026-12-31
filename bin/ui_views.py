"""Unified Tkinter / CustomTkinter UI Views, Panels, Wizards & First-Run Setup."""

from __future__ import annotations


# ===========================================================================
# Chat UI Helpers (absorbed from hub_chat_ui.py)
# ===========================================================================

import queue
import re
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from typing import Any, Callable

import customtkinter as ctk

try:
    ctk.deactivate_automatic_dpi_awareness()
    _orig_ctk_dpi_check = getattr(ctk.ScalingTracker, "check_dpi_scaling", None)
    if callable(_orig_ctk_dpi_check) and not getattr(_orig_ctk_dpi_check, "_hub_safe", False):
        def _safe_check_dpi_scaling(cls, *args, **kwargs):
            try:
                return _orig_ctk_dpi_check(*args, **kwargs)
            except tk.TclError:
                cls.window_dpi_scaling_dict.clear()
                cls.window_widgets_dict.clear()
                cls.update_loop_running = False
                return None
        _safe_check_dpi_scaling._hub_safe = True  # type: ignore[attr-defined]
        ctk.ScalingTracker.check_dpi_scaling = classmethod(_safe_check_dpi_scaling)
except Exception:
    pass

import workspace as bk

BG_CANVAS, BG_SURFACE, BG_USER_CARD, BG_CODE = "#0d1117", "#161b22", "#132033", "#090d13"
BG_BTN_SEC, BG_BTN_SEC_H = "#21262d", "#30363d"
BG_BTN_PRI, BG_BTN_PRI_H = "#1f6feb", "#388bfd"
BG_BTN_STOP, BG_BTN_STOP_H = "#b91c1c", "#dc2626"
BG_BTN_DIS, BORDER_DIS, FG_BTN_DIS = "#30363d", "#484f58", "#8b949e"
BORDER_SUBTLE, BORDER_USER = "#30363d", "#1f3a5f"
FG_PRIMARY, FG_WHITE, FG_HINT, FG_MUTED = "#e6edf3", "#ffffff", "#c9d1d9", "#8b949e"
FG_ACCENT, FG_GREEN, FG_AMBER, FG_RED = "#58a6ff", "#3fb950", "#d29922", "#f85149"

_CODE_FENCE_RE = re.compile(r"```([a-zA-Z0-9_+-]*)\n([\s\S]*?)```", re.M)


def parse_markdown_segments(text: str) -> list[tuple[str, str, str]]:
    """Split text into [('text', '', body) | ('code', lang, code), ...] segments."""
    src = str(text or "")
    out: list[tuple[str, str, str]] = []
    pos = 0
    for m in _CODE_FENCE_RE.finditer(src):
        if m.start() > pos:
            chunk = src[pos:m.start()].strip("\n")
            if chunk.strip():
                out.append(("text", "", chunk))
        out.append(("code", (m.group(1) or "").strip(), m.group(2).rstrip("\n")))
        pos = m.end()
    if pos < len(src):
        tail = src[pos:].strip("\n")
        if tail.strip() or not out:
            out.append(("text", "", tail))
    return out or [("text", "", src)]


class NativeChatUIFrame(ctk.CTkFrame):
    """Self-contained CustomTkinter dark Chat UI toggling cleanly with Embedded Cline UI."""

    def __init__(
        self,
        parent: tk.Widget,
        *,
        on_return_to_cline: Callable[[], None] | None = None,
        show_thinking_provider: Callable[[], bool] | None = None,
        on_status: Callable[[str], None] | None = None,
        vault_path: Path | None = None,
    ) -> None:
        super().__init__(parent, fg_color=BG_CANVAS, corner_radius=0, border_width=0)
        self._on_return_to_cline = on_return_to_cline or (lambda: None)
        self._show_thinking_provider = show_thinking_provider or (lambda: True)
        self._on_status = on_status or (lambda _m: None)
        self._vault_path = vault_path

        self._slot: dict[str, Any] | None = None
        self._web_url: str = ""
        self.messages: list[dict[str, str]] = []
        self._busy: bool = False
        self._llm_ready: bool = True
        self._llm_wait_badge: str = ""
        self._llm_wait_hint: str = ""
        self._default_hint: str = "Enter / Send \u27a4: submit  \u00b7  Shift+Enter: new line  \u00b7  /clear  \u00b7  /exit"
        self._cancel_ev: threading.Event | None = None
        self._stream_q: queue.Queue = queue.Queue()
        self._drain_job: str | None = None
        self._wrap_px: int = 680
        self._card_text_labels: list[ctk.CTkLabel] = []
        self._empty_card: ctk.CTkFrame | None = None
        self._active_card: dict[str, Any] | None = None
        try:
            self._dpi_scale: float = max(1.0, float(self.winfo_fpixels("1i")) / 96.0)
        except Exception:
            self._dpi_scale = 1.0
        self._build_ui()

    def _fs(self, px_at_96: int) -> int:
        """Scale CustomTkinter pixel font sizes cleanly for the monitor's Windows DPI."""
        return max(12, int(round(px_at_96 * self._dpi_scale)))

    def _sz(self, px_at_96: int) -> int:
        """Scale container/button pixel dimensions cleanly for the monitor's Windows DPI."""
        return max(1, int(round(px_at_96 * self._dpi_scale)))

    @property
    def is_busy(self) -> bool:
        return self._busy

    @property
    def active_slot_num(self) -> int | None:
        return int(self._slot["slot"]) if (self._slot and self._slot.get("slot")) else None

    def _build_ui(self) -> None:
        self.header_bar = ctk.CTkFrame(
            self, fg_color=BG_SURFACE, corner_radius=0, border_width=1, border_color=BORDER_SUBTLE, height=self._sz(46),
        )
        self.header_bar.pack(fill="x", side="top")
        self.header_bar.pack_propagate(False)
        ctk.CTkLabel(self.header_bar, text="\u276f Chat UI", text_color=FG_ACCENT, font=("Consolas", self._fs(16), "bold")).pack(side="left", padx=(12, 8))
        self.title_lbl = ctk.CTkLabel(self.header_bar, text="Select an online LLM", text_color=FG_PRIMARY, font=("Segoe UI", self._fs(15), "bold"), anchor="w")
        self.title_lbl.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.status_pill = ctk.CTkLabel(
            self.header_bar, text="Ready", fg_color=BG_BTN_SEC, text_color=FG_GREEN,
            corner_radius=10, font=("Consolas", self._fs(13), "bold"), padx=10, pady=3,
        )
        self.status_pill.pack(side="left", padx=(0, 8))
        self.cline_btn = ctk.CTkButton(
            self.header_bar, text="\u2190 Cline UI", width=self._sz(104), height=self._sz(30), corner_radius=6,
            fg_color=BG_BTN_PRI, hover_color=BG_BTN_PRI_H, text_color=FG_WHITE,
            font=("Segoe UI", self._fs(13), "bold"), command=self._on_return_to_cline,
        )
        self.cline_btn.pack(side="right", padx=(6, 10))
        self.clear_btn = ctk.CTkButton(
            self.header_bar, text="Clear Chat", width=self._sz(88), height=self._sz(30), corner_radius=6,
            fg_color=BG_BTN_SEC, hover_color=BG_BTN_SEC_H, text_color=FG_PRIMARY,
            border_width=1, border_color=BORDER_SUBTLE, font=("Segoe UI", self._fs(13), "bold"), command=self.clear_history,
        )
        self.clear_btn.pack(side="right", padx=(6, 0))
        self.web_btn = ctk.CTkButton(
            self.header_bar, text="Web UI \u2197", width=self._sz(92), height=self._sz(30), corner_radius=6,
            fg_color=BG_BTN_SEC, hover_color=BG_BTN_SEC_H, text_color=FG_ACCENT,
            border_width=1, border_color=BORDER_SUBTLE, font=("Segoe UI", self._fs(13), "bold"),
            command=lambda: webbrowser.open(self._web_url) if self._web_url else None,
        )

        self.composer_outer = ctk.CTkFrame(self, fg_color=BG_SURFACE, corner_radius=0, border_width=1, border_color=BORDER_SUBTLE)
        self.composer_outer.pack(fill="x", side="bottom")
        self.composer_box = ctk.CTkFrame(self.composer_outer, fg_color=BG_CANVAS, corner_radius=10, border_width=1, border_color=BORDER_SUBTLE)
        self.composer_box.pack(fill="x", padx=12, pady=(10, 3))
        ctk.CTkLabel(self.composer_box, text="\u276f", text_color=FG_ACCENT, font=("Consolas", self._fs(18), "bold")).pack(side="left", anchor="n", padx=(10, 6), pady=10)
        self.action_btn = ctk.CTkButton(
            self.composer_box, text="Send \u27a4", width=self._sz(96), height=self._sz(36), corner_radius=8,
            fg_color=BG_BTN_PRI, hover_color=BG_BTN_PRI_H, text_color=FG_WHITE,
            font=("Segoe UI", self._fs(14), "bold"), command=self._on_action_btn,
        )
        self.action_btn.pack(side="right", anchor="s", padx=(6, 8), pady=10)
        self.input_box = ctk.CTkTextbox(
            self.composer_box, height=self._sz(68), fg_color=BG_CANVAS, text_color=FG_PRIMARY,
            border_width=0, corner_radius=6, font=("Segoe UI", self._fs(16)), wrap="word",
        )
        self.input_box.pack(side="left", fill="both", expand=True, padx=(2, 4), pady=8)
        self.input_box._textbox.configure(insertbackground=FG_ACCENT, selectbackground="#264f78")
        # Enter sends the instruction (matching Send button); Shift+Enter inserts a newline.
        self.input_box._textbox.bind("<Return>", self._on_return_key)
        self.input_box._textbox.bind("<KP_Enter>", self._on_return_key)
        self.input_box._textbox.bind("<Shift-Return>", lambda _e: None)
        self.input_box._textbox.bind("<Shift-KP_Enter>", lambda _e: None)
        self.hint_lbl = ctk.CTkLabel(
            self.composer_outer, text=self._default_hint,
            text_color=FG_HINT, font=("Segoe UI", self._fs(14)), anchor="w",
        )
        self.hint_lbl.pack(fill="x", padx=16, pady=(0, 6))

        self.feed = ctk.CTkScrollableFrame(
            self, fg_color=BG_CANVAS, corner_radius=0,
            scrollbar_button_color=BG_BTN_SEC_H, scrollbar_button_hover_color="#484f58",
        )
        self.feed.pack(fill="both", expand=True, padx=4, pady=4)
        self.feed.bind("<Configure>", self._on_feed_resize)

    def _on_feed_resize(self, event=None) -> None:
        w = int(getattr(event, "width", 0) or self.feed.winfo_width() or 720)
        new_wrap = max(260, w - 64)
        if abs(new_wrap - self._wrap_px) < 12:
            return
        self._wrap_px = new_wrap
        alive: list[ctk.CTkLabel] = []
        for lbl in self._card_text_labels:
            try:
                if lbl.winfo_exists():
                    lbl.configure(wraplength=new_wrap)
                    alive.append(lbl)
            except tk.TclError:
                pass
        self._card_text_labels = alive

    def _scroll_bottom(self) -> None:
        try:
            self.feed._parent_canvas.update_idletasks()
            self.feed._parent_canvas.yview_moveto(1.0)
        except Exception:
            pass

    def _set_status(self, text: str, color: str = FG_GREEN) -> None:
        try:
            self.status_pill.configure(text=text, text_color=color)
        except tk.TclError:
            pass
        self._on_status(f"Chat UI: {text}")

    def set_slot(self, slot: dict[str, Any], *, reset_if_changed: bool = True) -> None:
        """Bind Chat UI to an LLM slot dict and refresh header, Web UI link & welcome state."""
        new_num = int(slot.get("slot") or 0)
        old_num = self.active_slot_num
        self._slot = dict(slot)
        mdl = str(slot.get("model") or "").strip() or "local-model"
        tier = str(slot.get("tier") or "Local")
        name = str(slot.get("name") or f"LLM {new_num}")
        self.title_lbl.configure(text=f"LLM {new_num} [{tier}] \u00b7 {name} ({mdl})")
        self._web_url = bk.resolve_llm_chat_url(slot, probe_webui=False)
        try:
            if self._web_url:
                if not self.web_btn.winfo_manager():
                    self.web_btn.pack(side="right", padx=(6, 0))
            elif self.web_btn.winfo_manager():
                self.web_btn.pack_forget()
        except tk.TclError:
            pass
        if reset_if_changed and (old_num != new_num or (not self.messages and self._empty_card is None)):
            self.clear_history(show_cleared_note=False)
        self._set_status("Ready", FG_GREEN)

    def _clear_feed_widgets(self) -> None:
        self._card_text_labels.clear()
        self._empty_card = None
        self._active_card = None
        for ch in list(self.feed.winfo_children()):
            try:
                ch.destroy()
            except Exception:
                pass

    def clear_history(self, *, show_cleared_note: bool = True) -> None:
        """Stop any running stream, reset messages list, and render clean welcome card."""
        if self._busy:
            self.stop_stream()
        self.messages = []
        self._clear_feed_widgets()
        slot = self._slot or {}
        mdl = str(slot.get("model") or "local-model")
        ep = str(slot.get("base_url") or slot.get("provider") or "")
        card = ctk.CTkFrame(self.feed, fg_color=BG_SURFACE, corner_radius=12, border_width=1, border_color=BORDER_SUBTLE)
        card.pack(fill="x", padx=24, pady=28)
        ctk.CTkLabel(card, text=f"\u25c6  {mdl}", text_color=FG_WHITE, font=("Segoe UI", self._fs(20), "bold")).pack(anchor="w", padx=18, pady=(16, 4))
        if ep:
            ctk.CTkLabel(card, text=f"Connected: {ep}", text_color=FG_ACCENT, font=("Consolas", self._fs(14))).pack(anchor="w", padx=18, pady=(0, 6))
        hint = "Direct streaming chat. Enter to send \u00b7 Shift+Enter for newline \u00b7 /clear to reset \u00b7 /exit to return to Cline."
        if show_cleared_note:
            hint = "[Conversation history cleared]\n" + hint
        hlbl = ctk.CTkLabel(card, text=hint, text_color=FG_MUTED, font=("Segoe UI", self._fs(15)), justify="left", anchor="w", wraplength=self._wrap_px)
        hlbl.pack(anchor="w", fill="x", padx=18, pady=(0, 16))
        self._card_text_labels.append(hlbl)
        self._empty_card = card
        self._set_status("Ready", FG_GREEN)

    def _dismiss_empty_card(self) -> None:
        if self._empty_card is not None:
            try:
                self._empty_card.destroy()
            except Exception:
                pass
            self._empty_card = None

    def _add_user_card(self, text: str) -> None:
        self._dismiss_empty_card()
        card = ctk.CTkFrame(self.feed, fg_color=BG_USER_CARD, corner_radius=10, border_width=1, border_color=BORDER_USER)
        card.pack(fill="x", padx=12, pady=(8, 4))
        ctk.CTkLabel(card, text="\u276f You", text_color=FG_ACCENT, font=("Consolas", self._fs(14), "bold")).pack(anchor="w", padx=14, pady=(10, 2))
        lbl = ctk.CTkLabel(card, text=text, text_color=FG_WHITE, font=("Segoe UI", self._fs(16)), justify="left", anchor="w", wraplength=self._wrap_px)
        lbl.pack(anchor="w", fill="x", padx=14, pady=(0, 12))
        self._card_text_labels.append(lbl)
        self._scroll_bottom()

    def _create_assistant_card(self, model_name: str) -> dict[str, Any]:
        self._dismiss_empty_card()
        card = ctk.CTkFrame(self.feed, fg_color=BG_SURFACE, corner_radius=10, border_width=1, border_color=BORDER_SUBTLE)
        card.pack(fill="x", padx=12, pady=(4, 8))
        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=14, pady=(10, 2))
        ctk.CTkLabel(top, text=f"\u25c6 {model_name}", text_color=FG_GREEN, font=("Consolas", self._fs(14), "bold")).pack(side="left")
        meta_lbl = ctk.CTkLabel(top, text="", text_color=FG_MUTED, font=("Consolas", self._fs(13)))
        meta_lbl.pack(side="right")
        think_host = ctk.CTkFrame(card, fg_color="transparent")
        body_host = ctk.CTkFrame(card, fg_color="transparent")
        body_host.pack(fill="x", padx=14, pady=(2, 12))
        body_lbl = ctk.CTkLabel(body_host, text="...", text_color=FG_PRIMARY, font=("Segoe UI", self._fs(16)), justify="left", anchor="w", wraplength=self._wrap_px)
        body_lbl.pack(anchor="w", fill="x")
        self._card_text_labels.append(body_lbl)
        self._scroll_bottom()
        return {
            "card": card, "meta_lbl": meta_lbl, "think_host": think_host,
            "think_box": None, "think_lbl": None, "think_open": True,
            "body_host": body_host, "body_lbl": body_lbl,
            "think_parts": [], "ans_parts": [],
        }


    def _ensure_think_box(self, state: dict[str, Any]) -> ctk.CTkLabel:
        if state["think_lbl"] is not None:
            return state["think_lbl"]
        th = state["think_host"]
        th.pack(fill="x", padx=14, pady=(4, 4), before=state["body_host"])
        box = ctk.CTkFrame(th, fg_color=BG_CODE, corner_radius=8, border_width=1, border_color=BORDER_SUBTLE)
        box.pack(fill="x")
        bar = ctk.CTkFrame(box, fg_color="transparent")
        bar.pack(fill="x", padx=10, pady=(6, 2))
        lbl = ctk.CTkLabel(
            box, text="", text_color=FG_MUTED, font=("Consolas", self._fs(14)),
            justify="left", anchor="w", wraplength=max(220, self._wrap_px - 24),
        )
        lbl.pack(anchor="w", fill="x", padx=10, pady=(0, 8))
        self._card_text_labels.append(lbl)

        def _toggle_think() -> None:
            state["think_open"] = not state["think_open"]
            if state["think_open"]:
                lbl.pack(anchor="w", fill="x", padx=10, pady=(0, 8))
                tbtn.configure(text="\u25bc Thinking")
            else:
                lbl.pack_forget()
                tbtn.configure(text="\u25b6 Thinking (hidden)")

        tbtn = ctk.CTkButton(
            bar, text="\u25bc Thinking", width=self._sz(130), height=self._sz(24), corner_radius=4,
            fg_color="transparent", hover_color=BG_BTN_SEC, text_color=FG_MUTED,
            font=("Consolas", self._fs(13), "bold"), anchor="w", command=_toggle_think,
        )
        tbtn.pack(side="left")
        state["think_box"] = box
        state["think_lbl"] = lbl
        return lbl

    def _render_final_markdown(self, state: dict[str, Any], full_text: str) -> None:
        segs = parse_markdown_segments(full_text)
        if not any(kind == "code" for kind, _, _ in segs):
            state["body_lbl"].configure(text=full_text)
            return
        host = state["body_host"]
        for ch in list(host.winfo_children()):
            try:
                ch.destroy()
            except Exception:
                pass
        for kind, lang, content in segs:
            if kind == "text":
                tl = ctk.CTkLabel(host, text=content, text_color=FG_PRIMARY, font=("Segoe UI", self._fs(16)), justify="left", anchor="w", wraplength=self._wrap_px)
                tl.pack(anchor="w", fill="x", pady=(2, 4))
                self._card_text_labels.append(tl)
            else:
                cb = ctk.CTkFrame(host, fg_color=BG_CODE, corner_radius=8, border_width=1, border_color=BORDER_SUBTLE)
                cb.pack(fill="x", pady=(4, 6))
                hdr = ctk.CTkFrame(cb, fg_color=BG_SURFACE, corner_radius=0, height=self._sz(30))
                hdr.pack(fill="x")
                hdr.pack_propagate(False)
                ctk.CTkLabel(hdr, text=(lang or "code"), text_color=FG_MUTED, font=("Consolas", self._fs(13), "bold")).pack(side="left", padx=10)

                def _copy_code(txt=content, btn_ref=None) -> None:
                    try:
                        self.clipboard_clear()
                        self.clipboard_append(txt)
                    except Exception:
                        pass
                    if btn_ref is not None:
                        try:
                            btn_ref.configure(text="Copied")
                            self.after(1200, lambda b=btn_ref: b.configure(text="Copy") if b.winfo_exists() else None)
                        except tk.TclError:
                            pass

                cbtn = ctk.CTkButton(
                    hdr, text="Copy", width=self._sz(62), height=self._sz(24), corner_radius=4,
                    fg_color=BG_BTN_SEC, hover_color=BG_BTN_SEC_H, text_color=FG_PRIMARY,
                    font=("Segoe UI", self._fs(12), "bold"),
                )
                cbtn.configure(command=lambda t=content, b=cbtn: _copy_code(t, b))
                cbtn.pack(side="right", padx=6, pady=3)
                lines_n = max(2, min(18, content.count("\n") + 1))
                code_box = ctk.CTkTextbox(
                    cb, height=lines_n * self._sz(22) + self._sz(14), fg_color=BG_CODE, text_color="#a5d6ff",
                    border_width=0, corner_radius=0, font=("Consolas", self._fs(14)), wrap="none",
                )
                code_box.insert("1.0", content)
                code_box.configure(state="disabled")
                code_box.pack(fill="x", padx=6, pady=(4, 6))

    def _on_return_key(self, event: tk.Event | None = None) -> str | None:
        """Enter submits the instruction (matching Send button); Shift+Enter inserts a newline."""
        if event is not None and bool(getattr(event, "state", 0) & 0x0001):
            return None
        if not self._busy:
            self.send_message()
        return "break"

    def _on_action_btn(self) -> None:
        if self._busy:
            self.stop_stream()
        else:
            self.send_message()

    def stop_stream(self) -> None:
        if self._cancel_ev is not None:
            self._cancel_ev.set()
        self._set_status("Stopping...", FG_AMBER)

    def set_llm_ready(self, ready: bool, *, badge: str = "", hint: str = "") -> None:
        """Enable blue Send when LLM is ready; mute & disable Send while server/model/context are not ready."""
        self._llm_ready = bool(ready)
        self._llm_wait_badge = (badge or "").strip()
        self._llm_wait_hint = (hint or "").strip()
        if self._busy:
            return
        try:
            if self._llm_ready:
                self.action_btn.configure(
                    state="normal", text="Send \u27a4", width=self._sz(96),
                    fg_color=BG_BTN_PRI, hover_color=BG_BTN_PRI_H, text_color=FG_WHITE,
                    border_width=0,
                )
                self.hint_lbl.configure(text=self._default_hint, text_color=FG_HINT)
                if str(self.status_pill.cget("text") or "") in ("Loading...", "LLM Offline", "Checking...", "Not Ready"):
                    self._set_status("Ready", FG_GREEN)
            else:
                btxt = self._llm_wait_badge or "Loading..."
                self.action_btn.configure(
                    state="disabled", text="Send \u27a4", width=self._sz(96),
                    fg_color=BG_BTN_DIS, hover_color=BG_BTN_DIS,
                    text_color=FG_BTN_DIS, text_color_disabled=FG_BTN_DIS,
                    border_width=1, border_color=BORDER_DIS,
                )
                self.hint_lbl.configure(
                    text=(self._llm_wait_hint or "Draft freely — Send unlocks automatically once the LLM server & model are Ready."),
                    text_color=FG_HINT,
                )
                self._set_status(btxt, FG_MUTED)
        except tk.TclError:
            pass

    def _set_busy_ui(self, busy: bool) -> None:
        self._busy = busy
        try:
            if busy:
                self.action_btn.configure(
                    state="normal", text="Stop", width=self._sz(96),
                    fg_color=BG_BTN_STOP, hover_color=BG_BTN_STOP_H, text_color=FG_WHITE,
                    border_width=0,
                )
            else:
                self.set_llm_ready(self._llm_ready, badge=self._llm_wait_badge, hint=self._llm_wait_hint)
        except tk.TclError:
            pass

    def send_message(self, prompt_override: str | None = None) -> bool:
        """Send composer text (or prompt_override) to the bound LLM slot with live streaming."""
        if self._busy:
            return False
        raw = prompt_override if prompt_override is not None else self.input_box.get("1.0", "end")
        prompt = (raw or "").strip()
        if not prompt:
            return False
        low = prompt.lower()
        if low in ("/exit", "/quit", "/cline"):
            try:
                self.input_box.delete("1.0", "end")
            except tk.TclError:
                pass
            self._on_return_to_cline()
            return True
        if low == "/clear":
            try:
                self.input_box.delete("1.0", "end")
            except tk.TclError:
                pass
            self.clear_history(show_cleared_note=True)
            return True
        if not self._llm_ready:
            # Preserve the user's drafted prompt in input_box while LLM is still loading / offline
            msg = self._llm_wait_hint or "LLM is still loading — Send will unlock once Ready."
            self._set_status(self._llm_wait_badge or "Loading...", FG_RED if "offline" in (self._llm_wait_badge or "").lower() else FG_AMBER)
            self._on_status(msg)
            return False
        try:
            self.input_box.delete("1.0", "end")
        except tk.TclError:
            pass
        if not self._slot:
            self._set_status("No LLM selected", FG_RED)
            return False

        slot = dict(self._slot)
        mdl = str(slot.get("model") or "").strip() or "local-model"
        self.messages.append({"role": "user", "content": prompt})
        msgs_snap = list(self.messages)
        self._add_user_card(prompt)
        self._active_card = self._create_assistant_card(mdl)
        self._set_busy_ui(True)
        self._set_status("Connecting...", FG_AMBER)
        cancel_ev = threading.Event()
        self._cancel_ev = cancel_ev
        show_think = bool(self._show_thinking_provider())

        def _worker() -> None:
            try:
                ok, full_txt, meta = bk.stream_simple_chat_turn(
                    slot, msgs_snap, temperature=0.7, max_tokens=int(slot.get("max_tokens") or 4096),
                    show_thinking=show_think,
                    on_chunk=lambda tok, is_th: self._stream_q.put(("think" if is_th else "delta", tok)),
                    on_status=lambda st: self._stream_q.put(("status", st)),
                    cancel_event=cancel_ev, vault_path=self._vault_path,
                )
                self._stream_q.put(("done", (ok, full_txt, meta, cancel_ev.is_set())))
            except Exception as ex:
                self._stream_q.put(("done", (False, str(ex), {}, cancel_ev.is_set())))

        threading.Thread(target=_worker, daemon=True, name="native-chat-ui").start()
        self._schedule_drain()
        return True

    def _schedule_drain(self) -> None:
        if self._drain_job is not None:
            return
        try:
            self._drain_job = self.after(30, self._drain_stream)
        except tk.TclError:
            self._drain_job = None

    def _drain_stream(self) -> None:
        self._drain_job = None
        st = self._active_card
        finished = False
        for _ in range(80):
            try:
                kind, payload = self._stream_q.get_nowait()
            except queue.Empty:
                break
            if kind == "status":
                self._set_status(str(payload)[:44], FG_AMBER)
            elif kind == "think" and st is not None:
                st["think_parts"].append(str(payload))
                tl = self._ensure_think_box(st)
                try:
                    tl.configure(text="".join(st["think_parts"]))
                except tk.TclError:
                    pass
                self._set_status("Thinking...", FG_AMBER)
                self._scroll_bottom()
            elif kind == "delta" and st is not None:
                st["ans_parts"].append(str(payload))
                try:
                    st["body_lbl"].configure(text="".join(st["ans_parts"]))
                except tk.TclError:
                    pass
                self._set_status("Streaming...", FG_AMBER)
                self._scroll_bottom()
            elif kind == "done":
                finished = True
                ok, full_txt, meta, was_cancel = payload
                ms = int((meta or {}).get("duration_ms") or 0)
                if st is not None:
                    if was_cancel:
                        cur = "".join(st["ans_parts"]).strip()
                        st["body_lbl"].configure(text=(cur + "\n[Stopped]") if cur else "[Stopped]", text_color=FG_AMBER)
                        st["meta_lbl"].configure(text="stopped")
                    elif ok:
                        final_txt = "".join(st["ans_parts"]).strip() or str(full_txt or "")
                        self._render_final_markdown(st, final_txt)
                        st["meta_lbl"].configure(text=f"\u2713 {ms / 1000:.1f}s")
                        self.messages.append({"role": "assistant", "content": final_txt})
                    else:
                        st["body_lbl"].configure(text=f"Error: {full_txt}", text_color=FG_RED)
                        st["meta_lbl"].configure(text="error")
                self._set_busy_ui(False)
                self._cancel_ev = None
                self._active_card = None
                self._set_status("Stopped" if was_cancel else ("Ready" if ok else "Error"), FG_AMBER if was_cancel else (FG_GREEN if ok else FG_RED))
                self._scroll_bottom()
                break
        if self._busy and not finished:
            self._schedule_drain()

    def get_transcript_text(self) -> str:
        """Return concatenated visible text from all cards in the feed."""
        parts: list[str] = []

        def _walk(w) -> None:
            for ch in w.winfo_children():
                if isinstance(ch, ctk.CTkLabel):
                    t = str(ch.cget("text") or "").strip()
                    if t:
                        parts.append(t)
                elif isinstance(ch, ctk.CTkTextbox):
                    t = str(ch.get("1.0", "end") or "").strip()
                    if t:
                        parts.append(t)
                else:
                    _walk(ch)

        _walk(self.feed)
        return "\n".join(parts)

    def focus_input(self) -> None:
        try:
            self.input_box._textbox.focus_set()
        except Exception:
            pass


def center_window_over_parent(win: tk.Misc, parent: tk.Misc | None = None) -> tuple[int, int]:
    """Position a Tk Toplevel window dead-center over its parent application window (clamped on-screen)."""
    try:
        win.update_idletasks()
        w = max(int(win.winfo_reqwidth() or 360), int(win.winfo_width() or 0))
        h = max(int(win.winfo_reqheight() or 140), int(win.winfo_height() or 0))
        scr_w = max(800, int(win.winfo_screenwidth() or 1920))
        scr_h = max(600, int(win.winfo_screenheight() or 1080))
        cand_ref = parent if (parent is not None and hasattr(parent, "winfo_exists") and parent.winfo_exists()) else getattr(tk, "_default_root", None)
        ref = cand_ref.winfo_toplevel() if (cand_ref is not None and hasattr(cand_ref, "winfo_exists") and cand_ref.winfo_exists()) else None
        if ref is not None:
            ref.update_idletasks()
            pw, ph = int(ref.winfo_width() or 0), int(ref.winfo_height() or 0)
            px, py = int(ref.winfo_rootx() or 0), int(ref.winfo_rooty() or 0)
            if pw >= 120 and ph >= 120:
                x, y = px + (pw - w) // 2, py + (ph - h) // 2
            else:
                x, y = (scr_w - w) // 2, (scr_h - h) // 2
        else:
            x, y = (scr_w - w) // 2, (scr_h - h) // 2
        x = max(16, min(x, max(16, scr_w - w - 16)))
        y = max(16, min(y, max(16, scr_h - h - 48)))
        win.geometry(f"+{x}+{y}")
        return x, y
    except Exception:
        return 100, 100


def show_centered_dialog(
    parent: tk.Misc | None,
    title: str,
    message: str,
    *,
    kind: str = "info",
    buttons: list[str] | tuple[str, ...] = ("OK",),
    default_button: str | None = None,
    cancel_value: str | None = None,
) -> str:
    """Display a clean modal dialog always centered within the main application form (never top-left)."""
    cand_ref = parent if (parent is not None and hasattr(parent, "winfo_exists") and parent.winfo_exists()) else getattr(tk, "_default_root", None)
    ref = cand_ref.winfo_toplevel() if (cand_ref is not None and hasattr(cand_ref, "winfo_exists") and cand_ref.winfo_exists()) else None
    dlg = tk.Toplevel(ref) if ref is not None else tk.Toplevel()
    dlg.withdraw()
    dlg.title(str(title or "AI Primer Agent"))
    if ref is not None:
        try:
            dlg.transient(ref)
        except Exception:
            pass
    dlg.resizable(False, False)
    dlg.configure(bg="#f5f5f5")
    acc_col, glyph = {
        "error": ("#b91c1c", "\u2716"),
        "warning": ("#b45309", "\u26a0"),
        "question": ("#1d4ed8", "?"),
        "info": ("#1d4ed8", "\u2139"),
    }.get((kind or "info").lower(), ("#1d4ed8", "\u2139"))

    outer = tk.Frame(dlg, bg="#f5f5f5", padx=16, pady=14)
    outer.pack(fill="both", expand=True)
    top_row = tk.Frame(outer, bg="#f5f5f5")
    top_row.pack(fill="x", pady=(0, 12))
    tk.Label(top_row, text=glyph, bg="#f5f5f5", fg=acc_col, font=("Segoe UI", 16, "bold"), width=2, anchor="n").pack(side="left", anchor="n", padx=(0, 10))
    tk.Label(top_row, text=str(message or "").strip(), bg="#f5f5f5", fg="#111827", font=("Segoe UI", 9), justify="left", anchor="w", wraplength=440).pack(side="left", fill="both", expand=True)

    btn_list = list(buttons or ("OK",))
    def_btn = default_button if (default_button in btn_list) else btn_list[0]
    cancel_v = cancel_value if cancel_value is not None else btn_list[-1]
    result = [cancel_v]

    def _pick(val: str) -> None:
        result[0] = val
        try:
            dlg.grab_release()
        except Exception:
            pass
        try:
            dlg.destroy()
        except Exception:
            pass

    brow = tk.Frame(outer, bg="#f5f5f5")
    brow.pack(fill="x", pady=(2, 0))
    for btxt in reversed(btn_list):
        is_def = (btxt == def_btn)
        b = tk.Button(
            brow, text=btxt, command=lambda v=btxt: _pick(v),
            font=("Segoe UI", 9, "bold" if is_def else "normal"),
            bg=("#1f6feb" if is_def else "#e5e7eb"), fg=("#ffffff" if is_def else "#111827"),
            activebackground=("#1a5bc4" if is_def else "#d1d5db"), activeforeground=("#ffffff" if is_def else "#111827"),
            relief="raised", bd=1, padx=12, pady=3, cursor="hand2",
        )
        b.pack(side="right", padx=(6, 0))
        if is_def:
            b.focus_set()

    dlg.protocol("WM_DELETE_WINDOW", lambda: _pick(cancel_v))
    dlg.bind("<Escape>", lambda _e: _pick(cancel_v))
    dlg.bind("<Return>", lambda _e: _pick(def_btn))
    center_window_over_parent(dlg, ref)
    dlg.deiconify()
    try:
        dlg.lift()
        dlg.grab_set()
    except Exception:
        pass
    try:
        (ref.wait_window(dlg) if ref is not None else dlg.wait_window())
    except Exception:
        pass
    return result[0]
class _CenteredMessageBoxFacade:
    """Drop-in replacement for tkinter.messagebox that always centers dialogs over the main app window."""

    @staticmethod
    def showerror(title: str = "", message: str = "", **kwargs: Any) -> str:
        return show_centered_dialog(kwargs.get("parent"), title, message, kind="error", buttons=("OK",))

    @staticmethod
    def showwarning(title: str = "", message: str = "", **kwargs: Any) -> str:
        return show_centered_dialog(kwargs.get("parent"), title, message, kind="warning", buttons=("OK",))

    @staticmethod
    def showinfo(title: str = "", message: str = "", **kwargs: Any) -> str:
        return show_centered_dialog(kwargs.get("parent"), title, message, kind="info", buttons=("OK",))

    @staticmethod
    def askyesno(title: str = "", message: str = "", **kwargs: Any) -> bool:
        return show_centered_dialog(kwargs.get("parent"), title, message, kind="question", buttons=("Yes", "No"), default_button="Yes", cancel_value="No") == "Yes"

    @staticmethod
    def askyesnocancel(title: str = "", message: str = "", **kwargs: Any) -> bool | None:
        r = show_centered_dialog(kwargs.get("parent"), title, message, kind="question", buttons=("Yes", "No", "Cancel"), default_button="Yes", cancel_value="Cancel")
        return True if r == "Yes" else (False if r == "No" else None)


centered_messagebox = _CenteredMessageBoxFacade()


# ===========================================================================
# Hybrid New Task & Capabilities Panel (absorbed from hub_playbook_ui.py)
# ===========================================================================

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, scrolledtext, ttk
from typing import Any, Callable

import workspace as bk

UI_BG = "#f2f2f2"
UI_CARD_BG = "#ffffff"
UI_HDR_BG = "#e6e6e6"
PLACEHOLDER_FG = "#777777"


class PlaceholderEntry(ttk.Entry):
    """Single-line Entry with clear grey placeholder hint that never submits as user data."""

    def __init__(self, master: tk.Misc, placeholder: str = "", default: str = "", **kw):
        self._var = tk.StringVar()
        super().__init__(master, textvariable=self._var, **kw)
        self._placeholder = placeholder or ""
        self._has_placeholder = False
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        if default:
            self.set_value(default)
        else:
            self._show_placeholder()

    def _show_placeholder(self) -> None:
        if self._placeholder and not self._var.get():
            self._has_placeholder = True
            self._var.set(self._placeholder)
            try:
                self.configure(foreground=PLACEHOLDER_FG)
            except tk.TclError:
                pass

    def _on_focus_in(self, _e=None) -> None:
        if self._has_placeholder:
            self._has_placeholder = False
            self._var.set("")
            try:
                self.configure(foreground="#000000")
            except tk.TclError:
                pass

    def _on_focus_out(self, _e=None) -> None:
        if not self._var.get().strip():
            self._var.set("")
            self._show_placeholder()

    def get_value(self) -> str:
        return "" if self._has_placeholder else self._var.get().strip()

    def set_value(self, text: str) -> None:
        self._has_placeholder = False
        try:
            self.configure(foreground="#000000")
        except tk.TclError:
            pass
        self._var.set(text or "")
        if not (text or "").strip():
            self._show_placeholder()


class PlaceholderText(tk.Text):
    """Multi-line Text widget with grey placeholder hint that never submits as user data."""

    def __init__(self, master: tk.Misc, placeholder: str = "", default: str = "", height: int = 3, **kw):
        super().__init__(
            master, height=height, wrap="word", font=("Segoe UI", 9),
            bg=UI_CARD_BG, fg="#000000", insertbackground="#000000", bd=1, relief="sunken", **kw,
        )
        self._placeholder = placeholder or ""
        self._has_placeholder = False
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        if default:
            self.set_value(default)
        else:
            self._show_placeholder()

    def _show_placeholder(self) -> None:
        if self._placeholder and not self.get("1.0", "end-1c").strip():
            self._has_placeholder = True
            self.delete("1.0", "end")
            self.insert("1.0", self._placeholder)
            self.configure(fg=PLACEHOLDER_FG)

    def _on_focus_in(self, _e=None) -> None:
        if self._has_placeholder:
            self._has_placeholder = False
            self.delete("1.0", "end")
            self.configure(fg="#000000")

    def _on_focus_out(self, _e=None) -> None:
        if not self.get("1.0", "end-1c").strip():
            self.delete("1.0", "end")
            self._show_placeholder()

    def get_value(self) -> str:
        return "" if self._has_placeholder else self.get("1.0", "end-1c").strip()

    def set_value(self, text: str) -> None:
        self._has_placeholder = False
        self.configure(fg="#000000")
        self.delete("1.0", "end")
        if text:
            self.insert("1.0", text)
        else:
            self._show_placeholder()


WORK_ITEM_TYPES = ("Task", "Issue", "Error Report", "Enhancement Request")
WORK_ITEM_PRIORITIES = ("High", "Medium", "Low")
WORK_ITEM_STATUSES = ("Open", "Scheduled", "In Progress", "Failed", "Completed", "Closed")
TASK_SCHEDULE_TYPES = ("One-Off", "Scheduled")
TASK_SCHEDULE_CADENCES = ("Hourly", "Daily", "Weekly", "Monthly", "On Startup")
STANDARD_TASK_TEMPLATE = "(Standard Form — No Playbook)"


def resolve_task_skills_and_tools(
    project_type: str,
    task_type: str = "Task",
    *,
    extra_platforms: list[str] | tuple[str, ...] | None = None,
    targets: list[dict[str, Any]] | None = None,
    activity: str = "",
    app_root: Path | None = None,
) -> dict[str, Any]:
    """Compute recommended & available Skills and Tools/MCPs scoped to (Project Type, Task Type, Workspaces, Template)."""
    pt = (project_type or "IT Services").strip() or "IT Services"
    extras = [str(p).strip() for p in (extra_platforms or []) if str(p).strip() and str(p).strip() != pt]
    all_plats = [pt] + extras
    tt = (task_type or "Task").strip() or "Task"

    try:
        installed = bk.list_installed_skills() or {}
    except Exception:
        installed = {}

    rec_skills: list[str] = []
    try:
        for s in bk.resolve_skills_for_context(pt, list(targets or []), activity=activity, extra_platforms=extras):
            nm = str(s.get("name") or "").strip()
            if nm and nm not in rec_skills:
                rec_skills.append(nm)
    except Exception:
        pass

    tt_skill_hints: list[str] = []
    if tt in ("Issue", "Error Report"):
        tt_skill_hints = ["debugging-wizard", "self-repair-ops", "verification-before-completion"]
    elif tt == "Enhancement Request":
        tt_skill_hints = ["verification-before-completion"]
        if "WordPress" in pt:
            tt_skill_hints.append("web-design-guidelines")
    for hint in tt_skill_hints:
        if hint in installed and hint not in rec_skills:
            rec_skills.append(hint)

    avail_skills = list(rec_skills) + sorted(k for k in installed.keys() if k not in rec_skills)

    rec_tools: list[str] = []
    try:
        for m in bk.resolve_mcps_for_platforms(all_plats):
            ms = str(m or "").strip()
            if ms and ms not in rec_tools:
                rec_tools.append(ms)
    except Exception:
        pass
    if tt in ("Issue", "Error Report"):
        for extra_t in ("self-repair", "mcp-debugger"):
            if extra_t not in rec_tools:
                rec_tools.append(extra_t)
        if any("wordpress" in p.lower() or "php" in p.lower() for p in all_plats):
            for wt in ("xdebug", "chrome-devtools"):
                if wt not in rec_tools:
                    rec_tools.append(wt)

    cat_tools: list[str] = []
    try:
        cat = bk.list_catalog_assets(app_root) or {}
        cat_tools = sorted(str(k) for k in (cat.get("tools") or {}).keys() if str(k).strip())
    except Exception:
        cat_tools = []
    for base_t in ("docs-hub", "web-search", "remote-ops", "self-repair", "open-interpreter", "mcp-debugger", "xdebug", "chrome-devtools"):
        if base_t not in cat_tools:
            cat_tools.append(base_t)
    avail_tools = list(rec_tools) + sorted(t for t in cat_tools if t not in rec_tools)

    return {
        "recommended_skills": rec_skills,
        "available_skills": avail_skills,
        "recommended_tools": rec_tools,
        "available_tools": avail_tools,
        "skill_descriptions": {k: str((v or {}).get("description") or "") for k, v in installed.items()},
    }


class TaskCapabilitiesSelector(ttk.LabelFrame):
    """Interactive per-task Skills & Tools verification panel (pre-selects recommended items by Project & Task Type)."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        on_change: Callable[[], None] | None = None,
        on_add_request: Callable[[], None] | None = None,
        app_root: Path | None = None,
        list_height: int = 86,
    ) -> None:
        super().__init__(parent, text="Skills & Tools to Deploy for This Task (Verify / Customise)", padding=(8, 6))
        self._on_change = on_change
        self._on_add_request = on_add_request
        self._app_root = app_root
        self._list_height = int(list_height or 86)
        self._skill_vars: dict[str, tk.BooleanVar] = {}
        self._tool_vars: dict[str, tk.BooleanVar] = {}
        self._rec_skills: set[str] = set()
        self._rec_tools: set[str] = set()
        self._last_ctx: dict[str, Any] = {}
        self.columnconfigure(0, weight=1, uniform="tcap")
        self.columnconfigure(1, weight=1, uniform="tcap")

        top = ttk.Frame(self)
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        self._summary_lbl = tk.Label(top, text="Skills (0) · Tools (0)", bg=UI_BG, fg="#1e7a46", font=("Segoe UI", 8, "bold"), anchor="w")
        self._summary_lbl.pack(side="left", fill="x", expand=True)
        if callable(self._on_add_request):
            ttk.Button(top, text="+ Add / Request", command=self._on_add_request, width=14).pack(side="right", padx=(6, 0))
        ttk.Button(top, text="Reset Recommended", command=self.reset_to_recommended, width=18).pack(side="right")

        self._sk_inner = self._build_scroll_list(row=1, col=0, title="Skills (★ Recommended)")
        self._tl_inner = self._build_scroll_list(row=1, col=1, title="Tools / MCPs (★ Recommended)")

    def _build_scroll_list(self, *, row: int, col: int, title: str) -> ttk.Frame:
        box = ttk.Frame(self)
        box.grid(row=row, column=col, sticky="nsew", padx=(0 if col == 0 else 6, 0))
        ttk.Label(box, text=title, font=("Segoe UI", 8, "bold")).pack(anchor="w")
        wrap = ttk.Frame(box)
        wrap.pack(fill="both", expand=True, pady=(2, 0))
        cv = tk.Canvas(wrap, height=self._list_height, bg=UI_CARD_BG, highlightthickness=1, highlightbackground="#cccccc")
        sb = ttk.Scrollbar(wrap, orient="vertical", command=cv.yview)
        inner = ttk.Frame(cv)
        win = cv.create_window((0, 0), window=inner, anchor="nw")
        cv.configure(yscrollcommand=sb.set)
        cv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        inner.bind("<Configure>", lambda _e, c=cv: c.configure(scrollregion=c.bbox("all")))
        cv.bind("<Configure>", lambda e, c=cv, w=win: c.itemconfigure(w, width=e.width))
        return inner

    def _notify(self) -> None:
        sk, tl = self.get_selected_skills(), self.get_selected_tools()
        s_txt = ", ".join("/" + s for s in sk[:4]) + ("…" if len(sk) > 4 else "")
        t_txt = ", ".join(tl[:4]) + ("…" if len(tl) > 4 else "")
        self._summary_lbl.configure(text=f"Selected — Skills ({len(sk)}): {s_txt}  |  Tools ({len(tl)}): {t_txt}")
        if callable(self._on_change):
            try:
                self._on_change()
            except Exception:
                pass

    def refresh_context(
        self, project_type: str, task_type: str = "Task", *,
        extra_platforms: list[str] | tuple[str, ...] | None = None,
        targets: list[dict[str, Any]] | None = None,
        activity: str = "", saved_skills: list[str] | None = None, saved_tools: list[str] | None = None,
    ) -> dict[str, Any]:
        info = resolve_task_skills_and_tools(
            project_type, task_type, extra_platforms=extra_platforms, targets=targets, activity=activity, app_root=self._app_root,
        )
        self._last_ctx = info
        self._rec_skills, self._rec_tools = set(info["recommended_skills"]), set(info["recommended_tools"])
        init_sk = set(saved_skills) if saved_skills is not None else set(self._rec_skills)
        init_tl = set(saved_tools) if saved_tools is not None else set(self._rec_tools)
        for inner, store, items, recs, chosen, pfx in (
            (self._sk_inner, self._skill_vars, info["available_skills"], self._rec_skills, init_sk, "/"),
            (self._tl_inner, self._tool_vars, info["available_tools"], self._rec_tools, init_tl, ""),
        ):
            for ch in list(inner.winfo_children()):
                ch.destroy()
            store.clear()
            for nm in items:
                v = tk.BooleanVar(value=(nm in chosen))
                store[nm] = v
                lbl = f"★ {pfx}{nm}" if nm in recs else f"   {pfx}{nm}"
                ttk.Checkbutton(inner, text=lbl, variable=v, command=self._notify).pack(anchor="w", padx=4, pady=1)
        self._notify()
        return info

    def reset_to_recommended(self) -> None:
        for nm, v in self._skill_vars.items():
            v.set(nm in self._rec_skills)
        for nm, v in self._tool_vars.items():
            v.set(nm in self._rec_tools)
        self._notify()

    def set_selection(self, skills: list[str] | None = None, tools: list[str] | None = None) -> None:
        if skills is not None:
            ss = {str(x).strip() for x in skills if str(x).strip()}
            for nm, v in self._skill_vars.items():
                v.set(nm in ss)
        if tools is not None:
            ts = {str(x).strip() for x in tools if str(x).strip()}
            for nm, v in self._tool_vars.items():
                v.set(nm in ts)
        self._notify()

    def get_selected_skills(self) -> list[str]:
        return [nm for nm, v in self._skill_vars.items() if bool(v.get())]

    def get_selected_tools(self) -> list[str]:
        return [nm for nm, v in self._tool_vars.items() if bool(v.get())]


class InlinePlaybookPanel(ttk.Frame):
    """Unified Hybrid New Task Form (Cline UI + Project Explorer): spacious layout, context-driven fields, per-task Skills/Tools verification & collapsible Brief Preview."""

    def __init__(
        self,
        parent: tk.Misc,
        app,
        *,
        entity_type: str = "task",
        platform: str = "IT Services",
        on_submit: Callable[[dict[str, Any], bool], None] | None = None,
        on_cancel: Callable[[], None] | None = None,
    ):
        super().__init__(parent, padding=6)
        self.app = app
        self._on_submit = on_submit
        self._on_cancel = on_cancel
        self._all_targets: list[dict[str, Any]] = []
        self._target_map: dict[str, dict[str, Any]] = {}
        self._selected_targets: list[dict[str, Any]] = []
        self._pb_map: dict[str, str] = {}
        self._field_widgets: dict[str, tuple[dict[str, Any], tk.Widget]] = {}
        self._show_preview: bool = False

        self.entity_var = tk.StringVar(value=bk.ENTITY_LABELS.get(entity_type, "Task"))
        self._entity_rev = {v: k for k, v in bk.ENTITY_LABELS.items()}
        self.item_type_var = tk.StringVar(value="Task")
        self.priority_var = tk.StringVar(value="Medium")
        self.status_choice_var = tk.StringVar(value="Open")
        self.app_area_var = tk.StringVar(value="")
        self.ui_element_var = tk.StringVar(value="")
        self.sched_type_var = tk.StringVar(value="One-Off")
        self.sched_cadence_var = tk.StringVar(value="Daily")
        self.sched_time_var = tk.StringVar(value="")
        self.platform_var = tk.StringVar(value=platform if platform in bk.PLATFORMS else "IT Services")
        self.extra_platform_vars: dict[str, tk.BooleanVar] = {pf: tk.BooleanVar(value=False) for pf in bk.PLATFORMS}
        self._extra_platform_chks: dict[str, ttk.Checkbutton] = {}
        self.playbook_var = tk.StringVar()
        self.target_pick_var = tk.StringVar()
        self.skills_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="")

        self._build_ui()
        self.configure_context(entity_type=entity_type, platform=platform)

    def _build_ui(self) -> None:
        hdr = tk.Frame(self, bg=UI_HDR_BG, bd=1, relief="groove")
        hdr.pack(fill="x", pady=(0, 6))
        tk.Label(
            hdr, text="New Task / Work Item — Scoped to Project Type & Task Type",
            bg=UI_HDR_BG, fg="#000000", font=("Segoe UI", 9, "bold"), anchor="w", padx=8, pady=4,
        ).pack(side="left", fill="x", expand=True)
        ttk.Button(hdr, text="Cancel / Back", command=self._cancel).pack(side="right", padx=4, pady=2)
        self._preview_btn = ttk.Button(hdr, text="Show Brief Preview", command=self._toggle_preview)
        self._preview_btn.pack(side="right", padx=(4, 0), pady=2)

        body_wrap = ttk.Frame(self)
        body_wrap.pack(fill="both", expand=True)
        self._form_cv = tk.Canvas(body_wrap, bg=UI_BG, highlightthickness=0)
        form_sb = ttk.Scrollbar(body_wrap, orient="vertical", command=self._form_cv.yview)
        self._form_inner = ttk.Frame(self._form_cv, padding=(4, 2))
        self._form_win = self._form_cv.create_window((0, 0), window=self._form_inner, anchor="nw")
        self._form_cv.configure(yscrollcommand=form_sb.set)
        self._form_cv.pack(side="left", fill="both", expand=True)
        form_sb.pack(side="right", fill="y")
        self._form_inner.bind("<Configure>", lambda _e: self._form_cv.configure(scrollregion=self._form_cv.bbox("all")))
        self._form_cv.bind("<Configure>", lambda e: self._form_cv.itemconfigure(self._form_win, width=e.width))

        f = self._form_inner
        f.columnconfigure(0, minsize=140)
        f.columnconfigure(1, weight=1)
        f.columnconfigure(3, weight=1)

        meta = ttk.Frame(f)
        meta.grid(row=0, column=0, columnspan=4, sticky="ew", pady=(0, 6))
        meta.columnconfigure(0, minsize=140)
        for ci in (1, 3, 5):
            meta.columnconfigure(ci, weight=1)
        ttk.Label(meta, text="Task Type *:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w")
        self.item_type_cb = ttk.Combobox(meta, textvariable=self.item_type_var, values=WORK_ITEM_TYPES, state="readonly", width=18)
        self.item_type_cb.grid(row=0, column=1, sticky="ew", padx=(6, 12))
        self.item_type_cb.bind("<<ComboboxSelected>>", lambda _e: self._on_task_type_change())
        ttk.Label(meta, text="Priority:", font=("Segoe UI", 9, "bold")).grid(row=0, column=2, sticky="w")
        ttk.Combobox(meta, textvariable=self.priority_var, values=WORK_ITEM_PRIORITIES, state="readonly", width=10).grid(row=0, column=3, sticky="ew", padx=(6, 12))
        ttk.Label(meta, text="Status:", font=("Segoe UI", 9, "bold")).grid(row=0, column=4, sticky="w")
        ttk.Combobox(meta, textvariable=self.status_choice_var, values=WORK_ITEM_STATUSES, state="readonly", width=12).grid(row=0, column=5, sticky="ew", padx=(6, 0))

        ttk.Label(f, text="Title / Summary *:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", pady=4)
        self.title_entry = PlaceholderEntry(f, placeholder="e.g. Audit slow queries & verify HTTPS TLS")
        self.title_entry.grid(row=1, column=1, columnspan=3, sticky="ew", padx=(6, 0), pady=4)
        self.title_entry.bind("<KeyRelease>", lambda _e: self._update_preview())

        ttk.Label(f, text="Project Type:", font=("Segoe UI", 9, "bold")).grid(row=2, column=0, sticky="w", pady=4)
        self.platform_cb = ttk.Combobox(f, textvariable=self.platform_var, values=list(bk.PLATFORMS), state="readonly", width=22)
        self.platform_cb.grid(row=2, column=1, sticky="ew", padx=(6, 12), pady=4)
        self.platform_cb.bind("<<ComboboxSelected>>", lambda _e: self._on_platform_or_service_change())
        ttk.Label(f, text="Task Template:", font=("Segoe UI", 9, "bold")).grid(row=2, column=2, sticky="w", pady=4)
        self.playbook_cb = ttk.Combobox(f, textvariable=self.playbook_var, state="readonly", width=34)
        self.playbook_cb.grid(row=2, column=3, sticky="ew", padx=(6, 0), pady=4)
        self.playbook_cb.bind("<<ComboboxSelected>>", lambda _e: self._on_template_change())
        self._build_ui_body(f)

    def _build_ui_body(self, f: ttk.Frame) -> None:
        self._area_lbl = ttk.Label(f, text="Application Area:", font=("Segoe UI", 9, "bold"))
        areas = ("",) + tuple(sorted(bk.ENHANCEMENT_AREA_ELEMENTS.keys(), key=lambda s: s.lower()))
        self.app_area_cb = ttk.Combobox(f, textvariable=self.app_area_var, values=areas, state="readonly", width=22)
        self.app_area_cb.bind("<<ComboboxSelected>>", lambda _e: self._sync_ui_elements())
        self._elem_lbl = ttk.Label(f, text="UI Element:", font=("Segoe UI", 9, "bold"))
        self.ui_elem_cb = ttk.Combobox(f, textvariable=self.ui_element_var, values=("",), state="readonly", width=22)

        self._sched_lbl = ttk.Label(f, text="Task Mode:", font=("Segoe UI", 9, "bold"))
        self._sched_row = ttk.Frame(f)
        self.sched_type_cb = ttk.Combobox(self._sched_row, textvariable=self.sched_type_var, values=TASK_SCHEDULE_TYPES, state="readonly", width=12)
        self.sched_type_cb.pack(side="left")
        self.sched_type_cb.bind("<<ComboboxSelected>>", lambda _e: self._sync_schedule_opts())
        self._sched_opts = ttk.Frame(self._sched_row)
        ttk.Label(self._sched_opts, text="Cadence:", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(12, 4))
        ttk.Combobox(self._sched_opts, textvariable=self.sched_cadence_var, values=TASK_SCHEDULE_CADENCES, state="readonly", width=11).pack(side="left")
        ttk.Label(self._sched_opts, text="At (opt):", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(12, 4))
        ttk.Entry(self._sched_opts, textvariable=self.sched_time_var, width=10).pack(side="left")

        self._desc_lbl = ttk.Label(f, text="Goal / Description:", font=("Segoe UI", 9, "bold"))
        self._desc_lbl.grid(row=5, column=0, sticky="nw", pady=4)
        self.desc_txt = PlaceholderText(f, placeholder="Describe what needs to be done, observed symptoms, or constraints...", height=3)
        self.desc_txt.grid(row=5, column=1, columnspan=3, sticky="ew", padx=(6, 0), pady=4)
        self.desc_txt.bind("<KeyRelease>", lambda _e: self._update_preview())

        self._check_lbl = ttk.Label(f, text="How to Check / Test:", font=("Segoe UI", 9, "bold"))
        self._check_lbl.grid(row=6, column=0, sticky="nw", pady=4)
        self.check_txt = PlaceholderText(f, placeholder="How should completion or the fix be verified?", height=2)
        self.check_txt.grid(row=6, column=1, columnspan=3, sticky="ew", padx=(6, 0), pady=4)
        self.check_txt.bind("<KeyRelease>", lambda _e: self._update_preview())

        self._fields_box = ttk.LabelFrame(f, text="Template-Specific Fields (* Required)", padding=(8, 6))
        self._fields_inner = ttk.Frame(self._fields_box)
        self._fields_inner.pack(fill="x", expand=True)

        self.cap_selector = TaskCapabilitiesSelector(f, on_change=self._update_preview, list_height=82)
        self.cap_selector.grid(row=8, column=0, columnspan=4, sticky="ew", pady=(6, 4))

        opt_box = ttk.LabelFrame(f, text="Workspaces / Services & Additional Project Types (Optional)", padding=(8, 4))
        opt_box.grid(row=9, column=0, columnspan=4, sticky="ew", pady=(4, 4))
        r_tgt = ttk.Frame(opt_box)
        r_tgt.pack(fill="x", pady=(0, 3))
        ttk.Label(r_tgt, text="Workspaces / Svcs:", font=("Segoe UI", 8, "bold"), width=18).pack(side="left")
        self.target_cb = ttk.Combobox(r_tgt, textvariable=self.target_pick_var, state="readonly", width=40)
        self.target_cb.pack(side="left", fill="x", expand=True)
        ttk.Button(r_tgt, text="Bind", command=self._add_selected_target).pack(side="left", padx=(4, 2))
        ttk.Button(r_tgt, text="Clear", command=self._clear_selected_targets).pack(side="left")
        self.bound_lbl = ttk.Label(opt_box, text="Bound: (none)", font=("Segoe UI", 8), foreground="#444444")
        self.bound_lbl.pack(fill="x", pady=(0, 3))
        t_box = ttk.Frame(opt_box)
        t_box.pack(fill="x")
        for idx, pf in enumerate(bk.PLATFORMS):
            chk = ttk.Checkbutton(t_box, text=pf, variable=self.extra_platform_vars[pf], command=self._on_platform_or_service_change)
            chk.grid(row=idx // 4, column=idx % 4, sticky="w", padx=(0, 8), pady=1)
            self._extra_platform_chks[pf] = chk

        self._preview_box = ttk.LabelFrame(f, text="Compiled Task Brief Preview", padding=4)
        self.preview_txt = scrolledtext.ScrolledText(
            self._preview_box, height=8, wrap="word", font=("Consolas", 9), bg=UI_CARD_BG, fg="#000000", state="disabled",
        )
        self.preview_txt.pack(fill="both", expand=True)

        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(6, 0))
        tk.Label(bar, textvariable=self.status_var, bg=UI_BG, fg="#c62828", font=("Segoe UI", 8, "bold"), anchor="w").pack(side="left", fill="x", expand=True)
        ttk.Button(bar, text="Cancel", command=self._cancel).pack(side="right", padx=(6, 0))
        ttk.Button(bar, text="Save Task", command=lambda: self._submit(send_to_console=False)).pack(side="right", padx=(6, 0))
        ttk.Button(bar, text="Save & Start in Cline", command=lambda: self._submit(send_to_console=True)).pack(side="right")

    def _toggle_preview(self) -> None:
        self._show_preview = not self._show_preview
        if self._show_preview:
            self._preview_box.grid(row=10, column=0, columnspan=4, sticky="ew", pady=(4, 4))
            self._preview_btn.configure(text="Hide Brief Preview")
            self._update_preview()
        else:
            self._preview_box.grid_remove()
            self._preview_btn.configure(text="Show Brief Preview")

    def _sync_ui_elements(self) -> None:
        area = self.app_area_var.get().strip()
        elems = ("",) + tuple(bk.ENHANCEMENT_AREA_ELEMENTS.get(area) or ()) if area else ("",)
        self.ui_elem_cb.configure(values=elems)
        if not area:
            self.ui_element_var.set("")
        elif self.ui_element_var.get() not in elems:
            self.ui_element_var.set(elems[1] if len(elems) > 1 else "")

    def _sync_schedule_opts(self) -> None:
        if self.sched_type_var.get().strip().lower() == "scheduled":
            self._sched_opts.pack(side="left")
        else:
            self._sched_opts.pack_forget()

    def _sync_context_visibility(self) -> None:
        """Show only fields relevant to the active Task Type (Task vs Issue / Error Report / Enhancement Request)."""
        it = self.item_type_var.get().strip() or "Task"
        is_ui_item = it in ("Issue", "Error Report", "Enhancement Request")
        if is_ui_item:
            self._area_lbl.grid(row=3, column=0, sticky="w", pady=4)
            self.app_area_cb.grid(row=3, column=1, sticky="ew", padx=(6, 12), pady=4)
            self._elem_lbl.grid(row=3, column=2, sticky="w", pady=4)
            self.ui_elem_cb.grid(row=3, column=3, sticky="ew", padx=(6, 0), pady=4)
            self._sched_lbl.grid_remove()
            self._sched_row.grid_remove()
        else:
            self._area_lbl.grid_remove()
            self.app_area_cb.grid_remove()
            self._elem_lbl.grid_remove()
            self.ui_elem_cb.grid_remove()
            self._sched_lbl.grid(row=4, column=0, sticky="w", pady=4)
            self._sched_row.grid(row=4, column=1, columnspan=3, sticky="ew", padx=(6, 0), pady=4)
            self._sync_schedule_opts()
        if it in ("Issue", "Error Report"):
            self._desc_lbl.configure(text="Error Details / Steps:")
            self._check_lbl.configure(text="Expected / Verification:")
        elif it == "Enhancement Request":
            self._desc_lbl.configure(text="Enhancement Goal:")
            self._check_lbl.configure(text="Acceptance Criteria:")
        else:
            self._desc_lbl.configure(text="Goal / Description:")
            self._check_lbl.configure(text="How to Check / Test:")

    def _on_task_type_change(self) -> None:
        self._sync_context_visibility()
        self._refresh_capabilities()
        self._update_preview()

    def _on_template_change(self) -> None:
        self._rebuild_fields()
        self._refresh_capabilities()

    def _refresh_capabilities(self) -> None:
        plats = self.get_selected_platforms()
        pb_id = self._pb_map.get(self.playbook_var.get(), "")
        pb = bk.PLAYBOOKS.get(pb_id, {}) if pb_id else {}
        self.cap_selector.refresh_context(
            plats[0],
            self.item_type_var.get().strip() or "Task",
            extra_platforms=plats[1:],
            targets=self._selected_targets,
            activity=str(pb.get("activity") or ""),
        )

    def get_selected_skills(self) -> list[str]:
        return self.cap_selector.get_selected_skills()

    def get_selected_tools(self) -> list[str]:
        return self.cap_selector.get_selected_tools()

    def configure_context(
        self,
        *,
        entity_type: str = "task",
        platform: str = "IT Services",
        extra_platforms: list[str] | None = None,
        initial_title: str = "",
        prebound_targets: list[dict[str, Any]] | None = None,
        lock_project_type: bool = False,
        item_type: str = "Task",
    ) -> None:
        self.entity_var.set(bk.ENTITY_LABELS.get(entity_type, "Task"))
        self.item_type_var.set(item_type if item_type in WORK_ITEM_TYPES else "Task")
        if platform in bk.PLATFORMS:
            self.platform_var.set(platform)
        self.platform_cb.configure(state=("disabled" if (lock_project_type and entity_type != "project") else "readonly"))
        base_pf = self.platform_var.get()
        ext_set = set(extra_platforms or [])
        for pf, var in self.extra_platform_vars.items():
            var.set(pf == base_pf or pf in ext_set)
            chk = self._extra_platform_chks.get(pf)
            if chk is not None:
                chk.configure(state=("disabled" if pf == base_pf else "normal"))
        self.title_entry.set_value(initial_title)
        self.status_var.set("")
        self._refresh_target_options()
        self._selected_targets = list(prebound_targets or [])
        self._update_bound_label()
        self._sync_context_visibility()
        self._refresh_playbooks()
        self._refresh_capabilities()

    def get_selected_platforms(self) -> list[str]:
        """Return [primary_platform, *additional_checked_platforms] in deterministic order."""
        base_pf = self.platform_var.get().strip() or "IT Services"
        out = [base_pf]
        for pf in bk.PLATFORMS:
            if pf != base_pf and bool(self.extra_platform_vars.get(pf, tk.BooleanVar(value=False)).get()):
                out.append(pf)
        return out

    def _refresh_target_options(self) -> None:
        self._all_targets = bk.list_targets(active_only=True, db_path=self.app._db_path)
        labels, mapping = bk.format_target_lookup_options(self._all_targets)
        self._target_map = mapping
        self.target_cb["values"] = labels
        self.target_pick_var.set(labels[0] if labels else "")

    def _add_selected_target(self) -> None:
        lbl = self.target_pick_var.get()
        t = self._target_map.get(lbl)
        if not t:
            return
        tid = int(t["id"])
        if not any(int(x.get("id", -1)) == tid for x in self._selected_targets):
            self._selected_targets.append(t)
        self._update_bound_label()
        self._on_platform_or_service_change()

    def _clear_selected_targets(self) -> None:
        self._selected_targets = []
        self._update_bound_label()
        self._on_platform_or_service_change()

    def _update_bound_label(self) -> None:
        if not self._selected_targets:
            self.bound_lbl.configure(text="Bound: (none — pick Computers, Services or Folders above)")
            return
        chips = [f"@{t.get('short_name') or t.get('title') or t.get('name')} ({t.get('service_app') or t.get('target_type')})" for t in self._selected_targets]
        self.bound_lbl.configure(text="Bound: " + "  |  ".join(chips))

    def _on_platform_or_service_change(self) -> None:
        base_pf = self.platform_var.get().strip() or "IT Services"
        for pf, chk in self._extra_platform_chks.items():
            if pf == base_pf:
                self.extra_platform_vars[pf].set(True)
                chk.configure(state="disabled")
            else:
                chk.configure(state="normal")
        self._refresh_playbooks()
        self._refresh_capabilities()

    def _refresh_playbooks(self) -> None:
        et = self._entity_rev.get(self.entity_var.get(), "task")
        plats = self.get_selected_platforms()
        seen_ids: set[str] = set()
        merged_pbs: list[dict[str, Any]] = []
        for pf in plats:
            for p in bk.list_playbooks(pf, et, self._selected_targets):
                if p["id"] not in seen_ids:
                    seen_ids.add(p["id"])
                    merged_pbs.append(p)
        self._pb_map = {STANDARD_TASK_TEMPLATE: ""}
        for p in merged_pbs:
            self._pb_map[p["title"]] = p["id"]
        titles = list(self._pb_map.keys())
        self.playbook_cb["values"] = titles
        if self.playbook_var.get() not in self._pb_map:
            self.playbook_var.set(titles[1] if len(titles) > 1 else titles[0])
        self._rebuild_fields()

    def _rebuild_fields(self) -> None:
        prev_vals = self.collect_values()
        for child in list(self._fields_inner.winfo_children()):
            child.destroy()
        self._field_widgets.clear()

        pb_id = self._pb_map.get(self.playbook_var.get(), "")
        fields = bk.get_playbook_fields(pb_id, self._selected_targets) if pb_id else []
        if not fields:
            self._fields_box.grid_remove()
            self._update_preview()
            return
        self._fields_box.grid(row=7, column=0, columnspan=4, sticky="ew", pady=(4, 4))
        self._fields_inner.columnconfigure(0, minsize=136)
        self._fields_inner.columnconfigure(1, weight=1)
        self._fields_inner.columnconfigure(2, minsize=136)
        self._fields_inner.columnconfigure(3, weight=1)

        compact = [fl for fl in fields if str(fl.get("kind") or "entry").lower() != "text"]
        multiline = [fl for fl in fields if str(fl.get("kind") or "entry").lower() == "text"]
        g_row = 0
        for i_c, f in enumerate(compact):
            col_pair = (i_c % 2) * 2
            if i_c > 0 and col_pair == 0:
                g_row += 1
            cap = f["caption"] + (" *" if f.get("required") else "") + ":"
            ttk.Label(self._fields_inner, text=cap, font=("Segoe UI", 9, "bold"), anchor="w").grid(
                row=g_row, column=col_pair, sticky="w", pady=4, padx=(8 if col_pair else 0, 6),
            )
            init_v = prev_vals.get(f["key"], "") or str(f.get("default") or "")
            if f.get("kind") == "combo":
                var = tk.StringVar(value=init_v or (f["options"][0] if f.get("options") else ""))
                w = ttk.Combobox(self._fields_inner, textvariable=var, values=f.get("options") or [], width=26)
                w._str_var = var
                w.bind("<<ComboboxSelected>>", lambda _e: self._update_preview())
                w.bind("<KeyRelease>", lambda _e: self._update_preview())
            else:
                w = PlaceholderEntry(self._fields_inner, placeholder=f.get("placeholder", ""), default=init_v)
                w.bind("<KeyRelease>", lambda _e: self._update_preview())
            w.grid(row=g_row, column=col_pair + 1, sticky="ew", pady=4)
            self._field_widgets[f["key"]] = (f, w)
        if compact:
            g_row += 1
        for f in multiline:
            cap = f["caption"] + (" *" if f.get("required") else "") + ":"
            ttk.Label(self._fields_inner, text=cap, font=("Segoe UI", 9, "bold"), anchor="nw").grid(
                row=g_row, column=0, sticky="nw", pady=4, padx=(0, 6),
            )
            init_v = prev_vals.get(f["key"], "") or str(f.get("default") or "")
            w = PlaceholderText(self._fields_inner, placeholder=f.get("placeholder", ""), default=init_v, height=3)
            w.bind("<KeyRelease>", lambda _e: self._update_preview())
            w.grid(row=g_row, column=1, columnspan=3, sticky="ew", pady=4)
            self._field_widgets[f["key"]] = (f, w)
            g_row += 1
        self._update_preview()

    def collect_values(self) -> dict[str, str]:
        vals: dict[str, str] = {}
        for k, (meta, w) in self._field_widgets.items():
            if isinstance(w, (PlaceholderEntry, PlaceholderText)):
                vals[k] = w.get_value()
            elif hasattr(w, "_str_var"):
                vals[k] = w._str_var.get().strip()
        return vals

    def compile_current(self) -> dict[str, Any]:
        et = self._entity_rev.get(self.entity_var.get(), "task")
        it = self.item_type_var.get().strip() or "Task"
        plats = self.get_selected_platforms()
        pf, extras = plats[0], plats[1:]
        pb_id = self._pb_map.get(self.playbook_var.get(), "")
        sel_skills = self.get_selected_skills()
        sel_tools = self.get_selected_tools()
        installed = bk.list_installed_skills() or {}
        active_skill_objs = [
            {"name": s, "description": str((installed.get(s) or {}).get("description") or "")}
            for s in sel_skills
        ]
        extra_note = f" (+ {', '.join(extras)})" if extras else ""
        self.skills_var.set(
            f"Verified Connectors{extra_note} — Skills ({len(sel_skills)}): {', '.join('/' + n for n in sel_skills[:6])}"
            f"  |  Tools ({len(sel_tools)}): {', '.join(sel_tools[:6])}"
        )
        desc_v = self.desc_txt.get_value()
        check_v = self.check_txt.get_value()
        vals = self.collect_values()
        if pb_id and pb_id in bk.PLAYBOOKS:
            res = bk.compile_llm_optimal_brief(
                entity_type=et, title=self.title_entry.get_value(), platform=pf,
                playbook_id=pb_id, values=vals,
                selected_targets=self._selected_targets, all_targets=self._all_targets,
                active_skills=active_skill_objs,
            )
            extra_sec: list[str] = []
            if desc_v:
                extra_sec.append(f"\n## Details / Description\n{desc_v}\n")
            if check_v:
                extra_sec.append(f"\n## How to Check / Test\n{check_v}\n")
            if sel_tools:
                extra_sec.append(f"\n## Verified Tools / MCPs\n- {', '.join(sel_tools)}\n")
            if extra_sec:
                res["brief_markdown"] = res["brief_markdown"].rstrip() + "\n" + "".join(extra_sec)
        else:
            lines = [
                f"# {it}: {self.title_entry.get_value() or '(Untitled)'}",
                f"- **Project Type:** {pf}" + (f" (+ {', '.join(extras)})" if extras else ""),
                f"- **Task Type:** {it}  |  **Priority:** {self.priority_var.get()}  |  **Status:** {self.status_choice_var.get()}",
            ]
            if it in ("Issue", "Error Report", "Enhancement Request") and self.app_area_var.get().strip():
                lines.append(f"- **Application Area:** {self.app_area_var.get().strip()}  |  **UI Element:** {self.ui_element_var.get().strip()}")
            if sel_skills:
                lines.append(f"- **Verified Skills:** {', '.join('/' + s for s in sel_skills)}")
            if sel_tools:
                lines.append(f"- **Verified Tools / MCPs:** {', '.join(sel_tools)}")
            if desc_v:
                lines.extend(["", "## Details / Description", desc_v])
            if check_v:
                lines.extend(["", "## How to Check / Test", check_v])
            res = {
                "entity_type": et, "title": self.title_entry.get_value(), "platform": pf,
                "playbook_id": "", "values": vals, "target_ids": [int(t["id"]) for t in self._selected_targets if t.get("id")],
                "brief_markdown": "\n".join(lines).strip() + "\n",
                "payload_json": "{}",
            }
        res.update({
            "item_type": it,
            "priority": self.priority_var.get().strip() or "Medium",
            "status": self.status_choice_var.get().strip() or "Open",
            "app_area": (self.app_area_var.get().strip() if it in ("Issue", "Error Report", "Enhancement Request") else ""),
            "ui_element": (self.ui_element_var.get().strip() if it in ("Issue", "Error Report", "Enhancement Request") else ""),
            "schedule_type": ("scheduled" if (it == "Task" and self.sched_type_var.get().strip().lower() == "scheduled") else "one_off"),
            "schedule_cadence": (self.sched_cadence_var.get().strip() if (it == "Task" and self.sched_type_var.get().strip().lower() == "scheduled") else ""),
            "schedule_time": (self.sched_time_var.get().strip() if (it == "Task" and self.sched_type_var.get().strip().lower() == "scheduled") else ""),
            "description": desc_v,
            "comments": check_v,
            "platforms": plats,
            "extra_platforms": extras,
            "active_skills": sel_skills,
            "selected_skills": sel_skills,
            "selected_tools": sel_tools,
            "mcps": sel_tools,
        })
        return res

    def _update_preview(self) -> None:
        try:
            compiled = self.compile_current()
            self.preview_txt.configure(state="normal")
            self.preview_txt.delete("1.0", "end")
            self.preview_txt.insert("1.0", compiled["brief_markdown"])
            self.preview_txt.configure(state="disabled")
        except Exception:
            pass

    def _submit(self, *, send_to_console: bool) -> None:
        title = self.title_entry.get_value()
        if not title:
            self.status_var.set("Please enter a Title before saving.")
            return
        pb_id = self._pb_map.get(self.playbook_var.get(), "")
        vals = self.collect_values()
        if pb_id:
            errs = bk.validate_playbook_values(pb_id, vals, self._selected_targets)
            if errs:
                self.status_var.set("Missing required field(s): " + " ".join(errs))
                return
        self.status_var.set("")
        compiled = self.compile_current()
        if self._on_submit:
            self._on_submit(compiled, send_to_console)

    def _cancel(self) -> None:
        if self._on_cancel:
            self._on_cancel()


# ===========================================================================
# New Project AI Onboarding Wizard (absorbed from hub_project_wizard_ui.py)
# ===========================================================================

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Any, Callable

import workspace as bk



class InlineProjectTargetWizard(ttk.Frame):
    """3-step inline guided wizard for creating or editing a Project together with its Target & Folders."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        initial_dir: str,
        initial_platform: str = "WordPress & Websites",
        initial_name: str = "",
        initial_desc: str = "",
        web_server: str = "",
        database: str = "",
        parent_projects: list[dict] | None = None,
        initial_parent_id: int | None = None,
        existing_targets: list[dict] | None = None,
        edit_mode: bool = False,
        on_confirm: Callable[[dict[str, Any]], None],
        on_cancel: Callable[[], None],
    ):
        super().__init__(parent, padding=8)
        self._on_confirm = on_confirm
        self._on_cancel = on_cancel
        self._edit_mode = bool(edit_mode)
        self._step = 0
        self._extra_folders: list[str] = []

        self._parent_map: dict[str, int | None] = {"(None — Top-Level Project)": None}
        init_par = "(None — Top-Level Project)"
        for pp in (parent_projects or []):
            lbl = f"{pp.get('title', 'Project')} [#{pp.get('id')}]"
            self._parent_map[lbl] = int(pp["id"])
            if initial_parent_id is not None and int(pp["id"]) == int(initial_parent_id):
                init_par = lbl

        self._existing_targets = [t for t in (existing_targets or []) if t.get("target_type") == "computer"]
        self._existing_map: dict[str, dict[str, Any]] = {}
        for t in self._existing_targets:
            lbl = f"@{t.get('short_name') or t.get('name')} — {t.get('name')} ({t.get('host') or '127.0.0.1'})"
            self._existing_map[lbl] = t

        # Header
        hdr = tk.Frame(self, bg=UI_HDR_BG, bd=1, relief="groove")
        hdr.pack(fill="x", pady=(0, 6))
        self._hdr_lbl = tk.Label(
            hdr, text="Project & Workspace Setup Wizard", bg=UI_HDR_BG, fg="#000000",
            font=("Segoe UI", 9, "bold"), anchor="w", padx=8, pady=4,
        )
        self._hdr_lbl.pack(side="left", fill="x", expand=True)
        ttk.Button(hdr, text="Back / Close", command=on_cancel).pack(side="right", padx=4, pady=2)

        # Step indicator bar
        self._step_lbl = tk.Label(
            self, text="", bg=UI_BG, fg="#1d4ed8", font=("Segoe UI", 9, "bold"), anchor="w",
        )
        self._step_lbl.pack(fill="x", pady=(0, 4))

        # Shared state variables
        self.name_var = tk.StringVar(value=initial_name or (Path(initial_dir).name if initial_dir else ""))
        self.dir_var = tk.StringVar(value=initial_dir)
        self.platform_var = tk.StringVar(value=initial_platform if initial_platform in bk.PLATFORMS else "WordPress & Websites")
        self.parent_var = tk.StringVar(value=init_par)
        self.desc_var = tk.StringVar(value=initial_desc)
        self.skills_var = tk.StringVar()

        # Step 2 Target vars
        self.target_mode_var = tk.StringVar(value="local")  # local | remote | existing
        self.existing_target_var = tk.StringVar(value=next(iter(self._existing_map), ""))
        self.host_var = tk.StringVar(value="127.0.0.1")
        self.os_var = tk.StringVar(value=bk.detect_host_os_label())
        self.proto_var = tk.StringVar(value="ssh-dpapi")
        self.port_var = tk.StringVar(value="443")
        self.url_var = tk.StringVar(value="http://localhost/")
        self.web_srv_var = tk.StringVar(value=web_server or bk.WEB_SERVERS[0])
        self.db_var = tk.StringVar(value=database or bk.DATABASES[0])
        self.xdebug_port_var = tk.StringVar(value="9003")
        self.inc_targets_var = tk.BooleanVar(value=True)
        self.err_var = tk.StringVar()

        # Container for current step page
        self._pages_host = ttk.Frame(self, padding=4)
        self._pages_host.pack(fill="both", expand=True)
        self._pages: list[ttk.Frame] = [self._build_step1(), self._build_step2(), self._build_step3()]

        # Validation + Footer buttons
        tk.Label(self, textvariable=self.err_var, fg="#c62828", bg=UI_BG, font=("Segoe UI", 9, "bold"), anchor="w").pack(fill="x", pady=(4, 2))
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(4, 0))
        self.back_btn = ttk.Button(bar, text="< Back", command=self._prev_step)
        self.back_btn.pack(side="left")
        ttk.Button(bar, text="Cancel", command=on_cancel).pack(side="right")
        self.next_btn = ttk.Button(bar, text="Next >", command=self._next_step)
        self.next_btn.pack(side="right", padx=(0, 6))

        self.name_var.trace_add("write", lambda *_: self._sync_folder_from_name())
        self._sync_platform()
        self._show_step(0)

    def _build_step1(self) -> ttk.Frame:
        f = ttk.Frame(self._pages_host)
        ttk.Label(f, text="Project Name *:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", pady=4)
        ttk.Entry(f, textvariable=self.name_var, width=48).grid(row=0, column=1, sticky="ew", padx=(8, 0), pady=4)
        ttk.Label(f, text="Project Type *:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", pady=4)
        cb = ttk.Combobox(f, textvariable=self.platform_var, values=list(bk.PLATFORMS), state="readonly", width=32)
        cb.grid(row=1, column=1, sticky="w", padx=(8, 0), pady=4)
        cb.bind("<<ComboboxSelected>>", lambda _e: self._sync_platform())
        ttk.Label(f, text="Project Folder *:", font=("Segoe UI", 9, "bold")).grid(row=2, column=0, sticky="w", pady=4)
        drow = ttk.Frame(f)
        drow.grid(row=2, column=1, sticky="ew", padx=(8, 0), pady=4)
        ttk.Entry(drow, textvariable=self.dir_var, width=42).pack(side="left", fill="x", expand=True)
        ttk.Button(drow, text="Browse...", command=self._browse_project_dir).pack(side="left", padx=(6, 0))
        ttk.Label(f, text="Parent Project:", font=("Segoe UI", 9, "bold")).grid(row=3, column=0, sticky="w", pady=4)
        ttk.Combobox(f, textvariable=self.parent_var, values=list(self._parent_map), state="readonly", width=40).grid(row=3, column=1, sticky="ew", padx=(8, 0), pady=4)
        ttk.Label(f, text="Description:", font=("Segoe UI", 9, "bold")).grid(row=4, column=0, sticky="w", pady=4)
        ttk.Entry(f, textvariable=self.desc_var, width=48).grid(row=4, column=1, sticky="ew", padx=(8, 0), pady=4)
        ttk.Label(
            f, text="Matching Workspace Services, templates, and Agent Skills are attached automatically for this Project Type.",
            foreground="#444444", font=("Segoe UI", 8),
        ).grid(row=5, column=0, columnspan=2, sticky="w", pady=(6, 0))
        f.columnconfigure(1, weight=1)
        return f

    def _build_step2(self) -> ttk.Frame:
        f = ttk.Frame(self._pages_host)
        mrow = ttk.Frame(f)
        mrow.pack(fill="x", pady=(0, 6))
        ttk.Label(mrow, text="Where does this project run?", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 10))
        ttk.Radiobutton(mrow, text="This Computer (localhost)", variable=self.target_mode_var, value="local", command=self._sync_target_mode).pack(side="left", padx=(0, 10))
        ttk.Radiobutton(mrow, text="Remote Computer / Server", variable=self.target_mode_var, value="remote", command=self._sync_target_mode).pack(side="left", padx=(0, 10))
        if self._existing_map:
            ttk.Radiobutton(mrow, text="Existing Workspace", variable=self.target_mode_var, value="existing", command=self._sync_target_mode).pack(side="left")

        self._exist_row = ttk.Frame(f)
        ttk.Label(self._exist_row, text="Select Workspace:", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Combobox(self._exist_row, textvariable=self.existing_target_var, values=list(self._existing_map), state="readonly", width=48).pack(side="left", padx=(8, 0))

        self._host_box = ttk.LabelFrame(f, text="Host / Connection Details", padding=6)
        self._host_box.pack(fill="x", pady=(0, 6))
        ttk.Label(self._host_box, text="Host / IP:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", pady=3)
        self._host_ent = ttk.Entry(self._host_box, textvariable=self.host_var, width=28)
        self._host_ent.grid(row=0, column=1, sticky="ew", padx=(6, 12), pady=3)
        ttk.Label(self._host_box, text="OS:", font=("Segoe UI", 9, "bold")).grid(row=0, column=2, sticky="w", pady=3)
        ttk.Combobox(self._host_box, textvariable=self.os_var, values=("Windows 11", "Windows 10", "Windows Server", "Linux", "macOS"), width=16).grid(row=0, column=3, sticky="w", padx=(6, 0), pady=3)
        ttk.Label(self._host_box, text="Protocol:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", pady=3)
        ttk.Combobox(self._host_box, textvariable=self.proto_var, values=("local", "ssh-dpapi", "winrm", "rdp", "https", "http"), state="readonly", width=16).grid(row=1, column=1, sticky="w", padx=(6, 12), pady=3)
        ttk.Label(self._host_box, text="Port:", font=("Segoe UI", 9, "bold")).grid(row=1, column=2, sticky="w", pady=3)
        ttk.Entry(self._host_box, textvariable=self.port_var, width=10).grid(row=1, column=3, sticky="w", padx=(6, 0), pady=3)
        self._host_box.columnconfigure(1, weight=1)

        self._plat_box = ttk.LabelFrame(f, text="Platform-Specific Settings", padding=6)
        self._plat_box.pack(fill="x", pady=(0, 6))
        ttk.Label(self._plat_box, text="Site / App URL:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", pady=3)
        ttk.Entry(self._plat_box, textvariable=self.url_var, width=44).grid(row=0, column=1, columnspan=3, sticky="ew", padx=(6, 0), pady=3)
        self._wp_lbl1 = ttk.Label(self._plat_box, text="Web Server:", font=("Segoe UI", 9, "bold"))
        self._wp_cb1 = ttk.Combobox(self._plat_box, textvariable=self.web_srv_var, values=bk.WEB_SERVERS, state="readonly", width=22)
        self._wp_lbl2 = ttk.Label(self._plat_box, text="Database:", font=("Segoe UI", 9, "bold"))
        self._wp_cb2 = ttk.Combobox(self._plat_box, textvariable=self.db_var, values=bk.DATABASES, state="readonly", width=22)
        self._plat_box.columnconfigure(1, weight=1)
        return f

    def _build_step3(self) -> ttk.Frame:
        f = ttk.Frame(self._pages_host)
        fbox = ttk.LabelFrame(f, text="Additional Source / Working Folders (Optional)", padding=6)
        fbox.pack(fill="x", pady=(0, 6))
        self.fld_list = tk.Listbox(fbox, height=4, bg=UI_CARD_BG, fg="#000000")
        self.fld_list.pack(side="left", fill="x", expand=True)
        fb = ttk.Frame(fbox)
        fb.pack(side="left", fill="y", padx=(6, 0))
        ttk.Button(fb, text="+ Add Folder...", command=self._add_extra_folder).pack(fill="x", pady=(0, 4))
        ttk.Button(fb, text="Remove", command=self._remove_extra_folder).pack(fill="x")
        sbox = ttk.LabelFrame(f, text="Review Summary", padding=6)
        sbox.pack(fill="both", expand=True)
        self.summary_var = tk.StringVar()
        ttk.Label(sbox, textvariable=self.summary_var, justify="left", font=("Consolas", 9)).pack(anchor="w", fill="x")
        return f

    def _sync_folder_from_name(self) -> None:
        if self._edit_mode:
            return
        nm = self.name_var.get().strip()
        if not nm:
            return
        cur = self.dir_var.get().strip()
        if not cur or cur.startswith(str(bk.PROJECTS_ROOT)):
            safe = "".join(c for c in nm if c not in r'\/:*?"<>|').strip()
            if safe:
                self.dir_var.set(str(bk.PROJECTS_ROOT / safe))

    def _browse_project_dir(self) -> None:
        bk.PROJECTS_ROOT.mkdir(parents=True, exist_ok=True)
        d = filedialog.askdirectory(parent=self.winfo_toplevel(), title="Select Project Folder", initialdir=self.dir_var.get() or str(bk.PROJECTS_ROOT))
        if d:
            self.dir_var.set(d)
            if not self.name_var.get().strip():
                self.name_var.set(Path(d).name)

    def _add_extra_folder(self) -> None:
        d = filedialog.askdirectory(parent=self.winfo_toplevel(), title="Add Additional Source / Working Folder")
        if d and d not in self._extra_folders:
            self._extra_folders.append(d)
            self.fld_list.insert("end", d)
            self._update_summary()

    def _remove_extra_folder(self) -> None:
        sel = self.fld_list.curselection()
        if sel:
            idx = int(sel[0])
            self.fld_list.delete(idx)
            del self._extra_folders[idx]
            self._update_summary()

    def _sync_platform(self) -> None:
        pf = self.platform_var.get()
        sks = bk.resolve_skills_for_context(pf)
        self.skills_var.set(", ".join(f"/{s['name']}" for s in sks) or "(default)")
        is_web = pf in ("WordPress & Websites", "PHP")
        for w in (self._wp_lbl1, self._wp_cb1, self._wp_lbl2, self._wp_cb2):
            w.grid_forget()
        if is_web:
            self._wp_lbl1.grid(row=1, column=0, sticky="w", pady=3)
            self._wp_cb1.grid(row=1, column=1, sticky="w", padx=(6, 12), pady=3)
            self._wp_lbl2.grid(row=1, column=2, sticky="w", pady=3)
            self._wp_cb2.grid(row=1, column=3, sticky="w", padx=(6, 0), pady=3)
            self._plat_box.pack(fill="x", pady=(0, 6))
        elif pf == "IT Services":
            self._plat_box.pack_forget()
        else:
            self._plat_box.pack(fill="x", pady=(0, 6))
        self._sync_target_mode()

    def _sync_target_mode(self) -> None:
        mode = self.target_mode_var.get()
        self._exist_row.pack_forget()
        if mode == "existing":
            self._exist_row.pack(fill="x", pady=(0, 6), before=self._host_box)
            self._host_box.pack_forget()
        else:
            if not self._host_box.winfo_manager():
                self._host_box.pack(fill="x", pady=(0, 6), before=self._plat_box if self._plat_box.winfo_manager() else None)
            if mode == "local":
                self.host_var.set("127.0.0.1")
                self.proto_var.set("local")
                self.os_var.set(bk.detect_host_os_label())
                self.port_var.set("80" if self.platform_var.get() in ("WordPress & Websites", "PHP") else "0")
            else:
                if self.host_var.get() == "127.0.0.1":
                    self.host_var.set("")
                if self.proto_var.get() == "local":
                    self.proto_var.set("ssh-dpapi" if self.os_var.get() in ("Linux", "macOS") else "winrm")
                if self.port_var.get() in ("0", ""):
                    self.port_var.set("22" if self.proto_var.get() == "ssh-dpapi" else "443")

    def _show_step(self, idx: int) -> None:
        self._step = max(0, min(2, idx))
        for p in self._pages:
            p.pack_forget()
        self._pages[self._step].pack(fill="both", expand=True)
        titles = [
            "Step 1 of 3 — Project Basics & Type",
            "Step 2 of 3 — Workspace Computer & Services",
            "Step 3 of 3 — Workspace Folders & Review",
        ]
        self._step_lbl.configure(text=titles[self._step])
        self.back_btn.configure(state=("disabled" if self._step == 0 else "normal"))
        self.next_btn.configure(text=("Create Project" if not self._edit_mode else "Save Project") if self._step == 2 else "Next >")
        if self._step == 2:
            self._update_summary()

    def _prev_step(self) -> None:
        self.err_var.set("")
        self._show_step(self._step - 1)

    def _next_step(self) -> None:
        self.err_var.set("")
        if self._step == 0:
            if not self.name_var.get().strip() or not self.dir_var.get().strip():
                self.err_var.set("Project Name and Project Folder are required.")
                return
            self._show_step(1)
        elif self._step == 1:
            if self.target_mode_var.get() == "remote" and not self.host_var.get().strip():
                self.err_var.set("Enter the Remote Host or IP address (or switch to 'This Computer').")
                return
            self._show_step(2)
        else:
            self._confirm()

    def _update_summary(self) -> None:
        mode = self.target_mode_var.get()
        tgt = self.existing_target_var.get() if mode == "existing" else f"{self.host_var.get()} ({self.os_var.get()}, {self.proto_var.get()}:{self.port_var.get()})"
        lines = [
            f"Project   : {self.name_var.get().strip()}  [{self.platform_var.get()}]",
            f"Folder    : {self.dir_var.get().strip()}",
            f"Workspace : {tgt}",
        ]
        if self.platform_var.get() in ("WordPress & Websites", "PHP") and self.url_var.get().strip():
            lines.append(f"URL/Stack : {self.url_var.get().strip()} ({self.web_srv_var.get()} / {self.db_var.get()})")
        if self._extra_folders:
            lines.append(f"Folders   : {len(self._extra_folders)} additional folder(s)")
        self.summary_var.set("\n".join(lines))

    def _confirm(self) -> None:
        mode = self.target_mode_var.get()
        ex_t = self._existing_map.get(self.existing_target_var.get()) if mode == "existing" else None
        try:
            port_i = int((self.port_var.get() or "0").strip())
        except ValueError:
            port_i = 0
        pf = self.platform_var.get()
        target_spec = {
            "mode": mode,
            "existing_target_id": int(ex_t["id"]) if ex_t else None,
            "host": self.host_var.get().strip() or "127.0.0.1",
            "os_type": self.os_var.get().strip() or bk.detect_host_os_label(),
            "protocol": self.proto_var.get().strip() or "local",
            "port": port_i,
            "url": self.url_var.get().strip() if pf in ("WordPress & Websites", "PHP") else "",
            "service_app": ("WordPress" if pf == "WordPress & Websites" else ("PHP / Xdebug" if pf == "PHP" else "")),
        }
        self._on_confirm({
            "project_dir": self.dir_var.get().strip(),
            "name": self.name_var.get().strip(),
            "platform": pf,
            "description": self.desc_var.get().strip(),
            "parent_project_id": self._parent_map.get(self.parent_var.get()),
            "web_server": self.web_srv_var.get() if pf == "WordPress & Websites" else "",
            "database": self.db_var.get() if pf == "WordPress & Websites" else "",
            "include_targets": bool(self.inc_targets_var.get()),
            "target_spec": target_spec,
            "extra_folders": list(self._extra_folders),
        })


class InlineOpenCreateProjectForm(ttk.Frame):
    """Concise single-page inline Project + Workspace creation form triggered by Open Project
    when the selected folder does not yet contain valid Cline project files (Project.md, .clinerules, .clineignore)."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        initial_dir: str,
        missing_files: list[str] | None = None,
        initial_platform: str = "IT Services",
        web_server: str = "",
        database: str = "",
        existing_targets: list[dict] | None = None,
        on_confirm: Callable[[dict[str, Any]], None],
        on_cancel: Callable[[], None],
    ):
        super().__init__(parent, padding=6)
        self._on_confirm = on_confirm
        self._on_cancel = on_cancel
        self._existing_targets = [t for t in (existing_targets or []) if t.get("target_type") == "computer"]
        self._existing_map: dict[str, dict[str, Any]] = {
            f"@{t.get('short_name') or t.get('name')} — {t.get('name')} ({t.get('host') or '127.0.0.1'})": t
            for t in self._existing_targets
        }

        hdr = tk.Frame(self, bg=UI_HDR_BG, bd=1, relief="groove")
        hdr.pack(fill="x", pady=(0, 4))
        miss_txt = f"  (Missing: {', '.join(missing_files)})" if missing_files else ""
        tk.Label(
            hdr,
            text=f"Initialize New Project & Workspace{miss_txt}",
            bg=UI_HDR_BG, fg="#000000", font=("Segoe UI", 9, "bold"), anchor="w", padx=8, pady=4,
        ).pack(side="left", fill="x", expand=True)
        ttk.Button(hdr, text="Cancel", command=on_cancel).pack(side="right", padx=4, pady=2)

        cv = tk.Canvas(self, bg=UI_BG, highlightthickness=0)
        sb = ttk.Scrollbar(self, orient="vertical", command=cv.yview)
        body = ttk.Frame(cv, padding=4)
        wid = cv.create_window((0, 0), window=body, anchor="nw")
        cv.configure(yscrollcommand=sb.set)
        cv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        body.bind("<Configure>", lambda _e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>", lambda e: cv.itemconfigure(wid, width=e.width))

        init_path = Path(initial_dir) if initial_dir else bk.PROJECTS_ROOT
        self.dir_var = tk.StringVar(value=str(init_path))
        self.name_var = tk.StringVar(value=init_path.name if initial_dir else "")
        self.platform_var = tk.StringVar(value=initial_platform if initial_platform in bk.PLATFORMS else "IT Services")
        self.extra_type_vars: dict[str, tk.BooleanVar] = {pf: tk.BooleanVar(value=False) for pf in bk.PLATFORMS}
        self.target_mode_var = tk.StringVar(value="local")
        self.existing_target_var = tk.StringVar(value=next(iter(self._existing_map), ""))
        self.ws_alias_var = tk.StringVar(value="localhost")
        self.host_var = tk.StringVar(value="127.0.0.1")
        self.os_var = tk.StringVar(value=bk.detect_host_os_label())
        self.proto_var = tk.StringVar(value="local")
        self.port_var = tk.StringVar(value="0")
        self.url_var = tk.StringVar(value="http://localhost/")
        self.web_srv_var = tk.StringVar(value=web_server or bk.WEB_SERVERS[0])
        self.db_var = tk.StringVar(value=database or bk.DATABASES[0])
        self.extra_folders_var = tk.StringVar(value="")
        self.connectors_var = tk.StringVar(value="")
        self.err_var = tk.StringVar(value="")
        self._spurious_vars: dict[str, tk.BooleanVar] = {}
        self._spurious_items: list[dict[str, Any]] = []
        self.move_refs_var = tk.BooleanVar(value=False)
        self.include_remote_var = tk.BooleanVar(value=True)
        self.include_oi_var = tk.BooleanVar(value=False)
        self.include_local_llm_var = tk.BooleanVar(value=False)
        self.create_child_exe_var = tk.BooleanVar(value=False)
        self._last_onboarding: dict[str, Any] = {}

        self._build_sections(body, on_cancel)
        self._refresh_spurious_scan()
        self._sync_ui()

    def _build_sections(self, body: ttk.Frame, on_cancel: Callable[[], None]) -> None:
        self._build_project_section(body)
        self._build_workspace_section(body, on_cancel)

    def _build_project_section(self, body: ttk.Frame) -> None:
        pbox = ttk.LabelFrame(body, text="1. Project Details (* Required)", padding=6)
        pbox.pack(fill="x", pady=(0, 6))
        pbox.columnconfigure(1, weight=1)
        pbox.columnconfigure(3, weight=1)

        ttk.Label(pbox, text="Project Folder *:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", pady=2)
        drow = ttk.Frame(pbox)
        drow.grid(row=0, column=1, columnspan=3, sticky="ew", padx=(6, 0), pady=2)
        ttk.Entry(drow, textvariable=self.dir_var).pack(side="left", fill="x", expand=True)
        ttk.Button(drow, text="Browse...", command=self._browse_dir, width=9).pack(side="left", padx=(4, 0))

        ttk.Label(pbox, text="Project Name *:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", pady=2)
        ttk.Entry(pbox, textvariable=self.name_var).grid(row=1, column=1, sticky="ew", padx=(6, 12), pady=2)
        ttk.Label(pbox, text="Primary Project Type *:", font=("Segoe UI", 9, "bold")).grid(row=1, column=2, sticky="w", pady=2)
        pcb = ttk.Combobox(pbox, textvariable=self.platform_var, values=list(bk.PLATFORMS), state="readonly", width=22)
        pcb.grid(row=1, column=3, sticky="ew", padx=(6, 0), pady=2)
        pcb.bind("<<ComboboxSelected>>", lambda _e: self._sync_ui())

        ttk.Label(pbox, text="Additional Types:", font=("Segoe UI", 9, "bold")).grid(row=2, column=0, sticky="nw", pady=2)
        t_wrap = ttk.Frame(pbox)
        t_wrap.grid(row=2, column=1, columnspan=3, sticky="ew", padx=(6, 0), pady=2)
        self._extra_type_chks: dict[str, ttk.Checkbutton] = {}
        for idx, pf in enumerate(bk.PLATFORMS):
            chk = ttk.Checkbutton(t_wrap, text=pf, variable=self.extra_type_vars[pf], command=self._sync_ui)
            chk.grid(row=idx // 4, column=idx % 4, sticky="w", padx=(0, 8), pady=1)
            self._extra_type_chks[pf] = chk

        ttk.Label(pbox, text="Project Goal *:", font=("Segoe UI", 9, "bold")).grid(row=3, column=0, sticky="nw", pady=2)
        self.desc_txt = tk.Text(pbox, height=2, wrap="word", font=("Segoe UI", 9), bg=UI_CARD_BG, fg="#000000", bd=1, relief="sunken")
        self.desc_txt.grid(row=3, column=1, columnspan=3, sticky="ew", padx=(6, 0), pady=2)

    def _build_workspace_section(self, body: ttk.Frame, on_cancel: Callable[[], None]) -> None:
        wbox = ttk.LabelFrame(body, text="2. Target Workspace & Stack (* Required)", padding=6)
        wbox.pack(fill="x", pady=(0, 6))
        mrow = ttk.Frame(wbox)
        mrow.pack(fill="x", pady=(0, 4))
        ttk.Label(mrow, text="Target Machine *:", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 8))
        ttk.Radiobutton(mrow, text="This Computer (localhost)", variable=self.target_mode_var, value="local", command=self._sync_ui).pack(side="left", padx=(0, 10))
        ttk.Radiobutton(mrow, text="Remote Computer (Windows / macOS / Linux)", variable=self.target_mode_var, value="remote", command=self._sync_ui).pack(side="left", padx=(0, 10))
        if self._existing_map:
            ttk.Radiobutton(mrow, text="Existing Workspace", variable=self.target_mode_var, value="existing", command=self._sync_ui).pack(side="left")

        self._exist_row = ttk.Frame(wbox)
        ttk.Label(self._exist_row, text="Select Workspace:", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Combobox(self._exist_row, textvariable=self.existing_target_var, values=list(self._existing_map), state="readonly", width=48).pack(side="left", padx=(6, 0), fill="x", expand=True)

        self._remote_grid = ttk.Frame(wbox)
        self._remote_grid.columnconfigure(1, weight=1)
        self._remote_grid.columnconfigure(3, weight=1)
        ttk.Label(self._remote_grid, text="Workspace Alias *:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", pady=2)
        ttk.Entry(self._remote_grid, textvariable=self.ws_alias_var, width=20).grid(row=0, column=1, sticky="ew", padx=(6, 12), pady=2)
        ttk.Label(self._remote_grid, text="Host / IP *:", font=("Segoe UI", 9, "bold")).grid(row=0, column=2, sticky="w", pady=2)
        ttk.Entry(self._remote_grid, textvariable=self.host_var, width=22).grid(row=0, column=3, sticky="ew", padx=(6, 0), pady=2)
        ttk.Label(self._remote_grid, text="Target OS *:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", pady=2)
        os_cb = ttk.Combobox(self._remote_grid, textvariable=self.os_var, values=("Windows 11", "Windows Server", "Linux", "macOS"), state="readonly", width=18)
        os_cb.grid(row=1, column=1, sticky="w", padx=(6, 12), pady=2)
        os_cb.bind("<<ComboboxSelected>>", lambda _e: self._sync_remote_defaults())
        ttk.Label(self._remote_grid, text="Protocol / Port:", font=("Segoe UI", 9, "bold")).grid(row=1, column=2, sticky="w", pady=2)
        pr_row = ttk.Frame(self._remote_grid)
        pr_row.grid(row=1, column=3, sticky="w", padx=(6, 0), pady=2)
        self._remote_proto_cb = ttk.Combobox(pr_row, textvariable=self.proto_var, values=("winrm", "ssh-dpapi", "ssh-key", "https", "http"), state="readonly", width=12)
        self._remote_proto_cb.pack(side="left")
        self._remote_proto_cb.bind("<<ComboboxSelected>>", self._on_remote_proto_change)
        ttk.Entry(pr_row, textvariable=self.port_var, width=7).pack(side="left", padx=(4, 0))

        self._web_row = ttk.Frame(wbox)
        ttk.Label(self._web_row, text="Site URL:", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Entry(self._web_row, textvariable=self.url_var, width=24).pack(side="left", fill="x", expand=True, padx=(4, 8))
        ttk.Label(self._web_row, text="Web Server:", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Combobox(self._web_row, textvariable=self.web_srv_var, values=list(bk.WEB_SERVERS), state="readonly", width=12).pack(side="left", padx=(4, 8))
        ttk.Label(self._web_row, text="Database:", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Combobox(self._web_row, textvariable=self.db_var, values=list(bk.DATABASES), state="readonly", width=12).pack(side="left", padx=(4, 0))

        ef_row = ttk.Frame(wbox)
        ef_row.pack(fill="x", pady=(4, 0))
        ttk.Label(ef_row, text="Extra Folders (Optional):", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Entry(ef_row, textvariable=self.extra_folders_var).pack(side="left", fill="x", expand=True, padx=(6, 4))
        ttk.Button(ef_row, text="+ Add...", command=self._add_extra_folder, width=8).pack(side="left")

        self._spurious_box = ttk.LabelFrame(body, text="3. Pre-Existing Non-Code / Distraction Artifacts (Auto-Ignored)", padding=6)
        self._spurious_list_frame = ttk.Frame(self._spurious_box)
        self._spurious_list_frame.pack(fill="x")
        self._move_refs_chk = ttk.Checkbutton(
            self._spurious_box,
            text="Also move checked reference docs (.docx/.pdf/.txt/.md) into docs\\reference\\ (non-destructive)",
            variable=self.move_refs_var,
        )
        self._move_refs_chk.pack(anchor="w", pady=(4, 0))

        self._cbox = ttk.LabelFrame(body, text="4. Onboarding Skills, Tools & Optional Child Application", padding=6)
        self._cbox.pack(fill="x", pady=(0, 4))
        opt_row = ttk.Frame(self._cbox)
        opt_row.pack(fill="x", pady=(0, 4))
        ttk.Checkbutton(opt_row, text="Remote Access (SSH+Bash / PowerShell / RDP)", variable=self.include_remote_var, command=self._sync_ui).pack(side="left", padx=(0, 10))
        ttk.Checkbutton(opt_row, text="Open Interpreter", variable=self.include_oi_var, command=self._sync_ui).pack(side="left", padx=(0, 10))
        ttk.Checkbutton(opt_row, text="LocalLLM (Optional)", variable=self.include_local_llm_var, command=self._sync_ui).pack(side="left", padx=(0, 10))
        ttk.Checkbutton(opt_row, text="Generate Child .exe in Folder (Optional)", variable=self.create_child_exe_var, command=self._sync_ui).pack(side="left")
        tk.Label(
            self._cbox, textvariable=self.connectors_var, bg=UI_BG, fg="#1e7a46",
            font=("Segoe UI", 8, "bold"), justify="left", anchor="w", wraplength=760,
        ).pack(fill="x")

        foot = ttk.Frame(body)
        foot.pack(fill="x", pady=(4, 0))
        tk.Label(foot, textvariable=self.err_var, bg=UI_BG, fg="#c62828", font=("Segoe UI", 9, "bold"), anchor="w").pack(side="left", fill="x", expand=True)
        ttk.Button(foot, text="Cancel", command=on_cancel).pack(side="right", padx=(6, 0))
        self.create_btn = ttk.Button(foot, text="Create & Open Project", command=self._submit)
        self.create_btn.pack(side="right")

    def _refresh_spurious_scan(self) -> None:
        pdir = self.dir_var.get().strip()
        pf = self.platform_var.get().strip() or "IT Services"
        items = bk.scan_spurious_artifacts(pdir, pf) if pdir and Path(pdir).is_dir() else []
        self._spurious_items = list(items)
        self._spurious_vars.clear()
        for w in self._spurious_list_frame.winfo_children():
            w.destroy()
        if not items:
            if self._spurious_box.winfo_manager():
                self._spurious_box.pack_forget()
            return
        if not self._spurious_box.winfo_manager():
            self._spurious_box.pack(fill="x", pady=(0, 6), before=self._cbox)
        tk.Label(
            self._spurious_list_frame,
            text=f"Found {len(items)} pre-existing non-code item(s) — checked items will be excluded via .clineignore, .gitignore & .ignore:",
            bg=UI_BG, fg="#92400e", font=("Segoe UI", 8, "bold"), anchor="w", justify="left",
        ).pack(fill="x", pady=(0, 2))
        has_movable = False
        for it in items[:16]:
            rel = str(it.get("rel_path") or "")
            var = tk.BooleanVar(value=bool(it.get("recommended_ignore", True)))
            self._spurious_vars[rel] = var
            if it.get("movable_ref"):
                has_movable = True
            sz = int(it.get("size_bytes") or 0)
            sz_txt = f" ({sz // 1024} KB)" if sz >= 2048 else ""
            ttk.Checkbutton(
                self._spurious_list_frame,
                text=f"{rel}{sz_txt} — {it.get('reason', '')}",
                variable=var,
            ).pack(anchor="w")
        if len(items) > 16:
            for it in items[16:]:
                rel = str(it.get("rel_path") or "")
                self._spurious_vars[rel] = tk.BooleanVar(value=bool(it.get("recommended_ignore", True)))
            tk.Label(
                self._spurious_list_frame,
                text=f"... plus {len(items) - 16} additional non-code item(s) auto-excluded.",
                bg=UI_BG, fg="#4b5563", font=("Segoe UI", 8, "italic"), anchor="w",
            ).pack(anchor="w")
        if has_movable:
            if not self._move_refs_chk.winfo_manager():
                self._move_refs_chk.pack(anchor="w", pady=(4, 0))
        elif self._move_refs_chk.winfo_manager():
            self._move_refs_chk.pack_forget()

    def _browse_dir(self) -> None:
        d = filedialog.askdirectory(parent=self.winfo_toplevel(), title="Select Project Folder", initialdir=self.dir_var.get() or str(bk.PROJECTS_ROOT))
        if d:
            self.dir_var.set(d)
            if not self.name_var.get().strip():
                self.name_var.set(Path(d).name)
            self._refresh_spurious_scan()

    def _add_extra_folder(self) -> None:
        d = filedialog.askdirectory(parent=self.winfo_toplevel(), title="Add Additional Working Folder")
        if d:
            cur = [x.strip() for x in self.extra_folders_var.get().split(";") if x.strip()]
            if d not in cur:
                cur.append(d)
            self.extra_folders_var.set("; ".join(cur))

    def _apply_default_port_if_unmodified(self, proto: str) -> None:
        cur = (self.port_var.get() or "").strip()
        defaults = {str(v) for v in bk.PROTOCOL_DEFAULT_PORTS.values()} | {"", "0"}
        if cur in defaults:
            self.port_var.set(str(bk.PROTOCOL_DEFAULT_PORTS.get(proto.lower(), 0)))

    def _on_remote_proto_change(self, _e=None) -> None:
        self._apply_default_port_if_unmodified(self.proto_var.get().strip())

    def _sync_remote_defaults(self) -> None:
        os_val = (self.os_var.get() or "").lower()
        new_proto = "winrm" if "win" in os_val else "ssh-dpapi"
        self.proto_var.set(new_proto)
        self._apply_default_port_if_unmodified(new_proto)

    def selected_platforms(self) -> list[str]:
        pf = self.platform_var.get().strip() or "IT Services"
        out = [pf]
        for k, var in self.extra_type_vars.items():
            if k != pf and bool(var.get()):
                out.append(k)
        return out

    def _sync_ui(self) -> None:
        pf = self.platform_var.get().strip() or "IT Services"
        for k, chk in self._extra_type_chks.items():
            if k == pf:
                self.extra_type_vars[k].set(True)
                chk.configure(state="disabled")
            else:
                chk.configure(state="normal")
        mode = self.target_mode_var.get()
        self._exist_row.pack_forget()
        self._remote_grid.pack_forget()
        if mode == "existing":
            self._exist_row.pack(fill="x", pady=(2, 4))
        elif mode == "remote":
            if self.host_var.get().strip() == "127.0.0.1":
                self.host_var.set("")
            if self.ws_alias_var.get().strip() == "localhost":
                self.ws_alias_var.set("")
            if self.proto_var.get().strip() == "local":
                self._sync_remote_defaults()
            self._remote_grid.pack(fill="x", pady=(2, 4))
        else:
            self.ws_alias_var.set("localhost")
            self.host_var.set("127.0.0.1")
            self.os_var.set(bk.detect_host_os_label())
            self.proto_var.set("local")
            self.port_var.set("0")

        plats = self.selected_platforms()
        if any(p in ("WordPress & Websites", "PHP") for p in plats):
            if not self._web_row.winfo_manager():
                self._web_row.pack(fill="x", pady=(2, 4))
        else:
            if self._web_row.winfo_manager():
                self._web_row.pack_forget()

        ob = bk.analyze_project_onboarding_needs(
            self.dir_var.get().strip(), plats[0], extra_project_types=plats[1:],
            include_remote_access=bool(self.include_remote_var.get()),
            include_open_interpreter=bool(self.include_oi_var.get()),
        )
        self._last_onboarding = ob
        rec_sks = list(ob.get("recommended_skills") or [])
        sk_str = ", ".join(f"/{s}" for s in rec_sks[:10]) + (f" (+{len(rec_sks) - 10} more)" if len(rec_sks) > 10 else "")
        stk_str = (", ".join(ob.get("detected_stacks") or []) or "Standard")
        child_note = "  |  Child .exe: YES (stripped to profile)" if self.create_child_exe_var.get() else "  |  Child .exe: No (run inside AI Primer Agent)"
        self.connectors_var.set(
            f"Detected Stack: {stk_str}{child_note}\n"
            f"Skills ({len(rec_sks)}): {sk_str}\n"
            f"Tools: {', '.join(ob.get('recommended_tools') or [])}  |  MCPs: {', '.join(ob.get('recommended_mcps') or [])}"
        )

    def _submit(self) -> None:
        self.err_var.set("")
        pdir = self.dir_var.get().strip()
        pname = self.name_var.get().strip()
        goal = self.desc_txt.get("1.0", "end-1c").strip()
        if not pdir:
            self.err_var.set("Project Folder is required.")
            return
        if not pname:
            self.err_var.set("Project Name is required.")
            return
        if not goal:
            self.err_var.set("Project Goal / Description is required so Cline has clear context.")
            return
        mode = self.target_mode_var.get()
        if mode == "remote" and not self.host_var.get().strip():
            self.err_var.set("Remote Host / IP is required (or select 'This Computer (localhost)').")
            return
        plats = self.selected_platforms()
        pf, extra_plats = plats[0], plats[1:]
        ex_t = self._existing_map.get(self.existing_target_var.get()) if mode == "existing" else None
        try:
            port_i = int((self.port_var.get() or "0").strip())
        except ValueError:
            port_i = 0
        extra_flds = [x.strip() for x in self.extra_folders_var.get().split(";") if x.strip()]
        is_web = any(p in ("WordPress & Websites", "PHP") for p in plats)
        checked_ignores = [rel for rel, var in self._spurious_vars.items() if bool(var.get())]
        self._on_confirm({
            "project_dir": pdir,
            "name": pname,
            "platform": pf,
            "extra_platforms": extra_plats,
            "description": goal,
            "web_server": self.web_srv_var.get().strip() if is_web else "",
            "database": self.db_var.get().strip() if is_web else "",
            "include_targets": True,
            "extra_folders": extra_flds,
            "extra_ignores": checked_ignores,
            "move_reference_docs": bool(self.move_refs_var.get()),
            "include_remote_access": bool(self.include_remote_var.get()),
            "include_open_interpreter": bool(self.include_oi_var.get()),
            "include_local_llm": bool(self.include_local_llm_var.get()),
            "create_child_exe": bool(self.create_child_exe_var.get()),
            "onboarding": dict(self._last_onboarding or {}),
            "target_spec": {
                "mode": mode,
                "existing_target_id": int(ex_t["id"]) if ex_t else None,
                "alias": self.ws_alias_var.get().strip() or (self.host_var.get().strip() if mode == "remote" else "localhost"),
                "host": self.host_var.get().strip() or "127.0.0.1",
                "os_type": self.os_var.get().strip() or bk.detect_host_os_label(),
                "protocol": self.proto_var.get().strip() or "local",
                "port": port_i,
                "url": self.url_var.get().strip() if is_web else "",
                "service_app": ("WordPress" if "WordPress & Websites" in plats else ("PHP / Xdebug" if "PHP" in plats else "")),
            },
        })



class InlineNewProjectForm(ttk.Frame):
    """Streamlined 1-screen New Project / New Application onboarding form (4 high-level Project Types + Skills/Tools)."""

    CUSTOM_TYPE_OPTION = "Custom"

    def __init__(
        self, parent: tk.Misc, *, initial_dir: str = "",
        project_types: list[str] | tuple[str, ...] | None = None,
        parent_projects: list[dict[str, Any]] | None = None,
        initial_parent_id: int | None = None,
        on_confirm: Callable[[dict[str, Any]], None],
        on_open_existing: Callable[[str], None] | None = None,
        on_cancel: Callable[[], None],
    ) -> None:
        super().__init__(parent, padding=8)
        self._init_dir_val = str(initial_dir or "")
        self._on_confirm, self._on_open_existing, self._on_cancel = on_confirm, on_open_existing, on_cancel
        self._last_scan: dict[str, Any] = {}
        self._cap_vars: dict[str, tk.BooleanVar] = {}
        self._cap_items: dict[str, dict[str, Any]] = {}
        self._ide_map: dict[str, tuple[str, dict[str, Any] | None]] = {}
        self._parent_map: dict[str, int | None] = {"(None — Top-Level Project)": None}
        self._init_parent_lbl = "(None — Top-Level Project)"
        for pp in (parent_projects or []):
            if str(pp.get("status") or "").lower() in ("deleted", "removed") or not pp.get("id"):
                continue
            lbl = f"{pp.get('title') or 'Project'} [{pp.get('platform') or 'Project'}] (#{pp['id']})"
            self._parent_map[lbl] = int(pp["id"])
            if initial_parent_id is not None and int(pp["id"]) == int(initial_parent_id):
                self._init_parent_lbl = lbl
        # Strictly 4 high-level Project Types (+ any previously saved user custom types; zero flat language clutter)
        base_high = list(bk.HIGH_LEVEL_PROJECT_TYPES)
        for pt in (project_types or ()):
            s = str(pt or "").strip()
            if s and s not in base_high and s != self.CUSTOM_TYPE_OPTION and s.lower() not in ("python", "powershell", "php", "c / c++", "excel vba", "c# / vb.net"):
                base_high.append(s)
        self._types_list = base_high
        self._combo_values = list(self._types_list) + [self.CUSTOM_TYPE_OPTION]

        hdr = tk.Frame(self, bg=UI_HDR_BG, bd=1, relief="groove")
        hdr.pack(fill="x", pady=(0, 6))
        tk.Label(hdr, text="New Project / Application — Streamlined AI Onboarding", bg=UI_HDR_BG, fg="#000000", font=("Segoe UI", 9, "bold"), anchor="w", padx=8, pady=5).pack(side="left", fill="x", expand=True)
        ttk.Button(hdr, text="Cancel", command=on_cancel).pack(side="right", padx=6, pady=2)

        body = ttk.Frame(self, padding=4)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        self._build_form_fields(body)
        self._on_type_change()
        self._run_folder_scan()

    def _build_form_fields(self, body: ttk.Frame) -> None:
        self.kind_var = tk.StringVar(value="portfolio")
        self.parent_var = tk.StringVar(value=self._init_parent_lbl)
        self.name_var = tk.StringVar(value=(Path(self._init_dir_val).name if self._init_dir_val else ""))
        self.dir_var = tk.StringVar(value=self._init_dir_val)
        self.type_var = tk.StringVar(value=self._types_list[0] if self._types_list else "Software Application")
        self.custom_type_var = tk.StringVar(value="")
        self.scan_var = tk.StringVar(value="Select a new or existing folder. Pre-existing files will be scanned automatically.")
        self.type_note_var = tk.StringVar(value="")
        self.err_var = tk.StringVar(value="")

        ttk.Label(body, text="Setup Kind *:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", pady=4)
        krow = ttk.Frame(body)
        krow.grid(row=0, column=1, sticky="ew", padx=(8, 0), pady=4)
        ttk.Radiobutton(krow, text="Project in AI Primer Agent Portfolio", variable=self.kind_var, value="portfolio", command=self._sync_kind_and_scan).pack(side="left", padx=(0, 14))
        ttk.Radiobutton(krow, text="New Standalone Application", variable=self.kind_var, value="standalone", command=self._sync_kind_and_scan).pack(side="left")
        self._parent_wrap = ttk.Frame(krow)
        ttk.Label(self._parent_wrap, text="Parent:", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(14, 4))
        self.parent_cb = ttk.Combobox(self._parent_wrap, textvariable=self.parent_var, values=list(self._parent_map), state="readonly", width=30)
        self.parent_cb.pack(side="left")
        if len(self._parent_map) > 1:
            self._parent_wrap.pack(side="left")

        ttk.Label(body, text="Project Folder *:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", pady=4)
        drow = ttk.Frame(body)
        drow.grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=4)
        self.dir_entry = ttk.Entry(drow, textvariable=self.dir_var)
        self.dir_entry.pack(side="left", fill="x", expand=True)
        self.browse_btn = ttk.Button(drow, text="Browse...", command=self._browse_folder, width=10)
        self.browse_btn.pack(side="left", padx=(6, 0))
        self.dir_entry.bind("<FocusOut>", lambda _e: self._run_folder_scan())

        self.scan_bar = tk.Frame(body, bg="#eef6ff", bd=1, relief="groove")
        self.scan_bar.grid(row=2, column=1, sticky="ew", padx=(8, 0), pady=(0, 4))
        self.scan_lbl = tk.Label(self.scan_bar, textvariable=self.scan_var, bg="#eef6ff", fg="#1e3a8a", font=("Segoe UI", 8), anchor="w", justify="left", wraplength=640, padx=6, pady=4)
        self.scan_lbl.pack(side="left", fill="x", expand=True)
        self.open_existing_btn = ttk.Button(self.scan_bar, text="Open Existing Project", command=self._open_existing)

        ttk.Label(body, text="Project Name *:", font=("Segoe UI", 9, "bold")).grid(row=3, column=0, sticky="w", pady=4)
        self.name_entry = ttk.Entry(body, textvariable=self.name_var)
        self.name_entry.grid(row=3, column=1, sticky="ew", padx=(8, 0), pady=4)

        ttk.Label(body, text="Project Type *:", font=("Segoe UI", 9, "bold")).grid(row=4, column=0, sticky="w", pady=4)
        trow = ttk.Frame(body)
        trow.grid(row=4, column=1, sticky="ew", padx=(8, 0), pady=4)
        self.type_cb = ttk.Combobox(trow, textvariable=self.type_var, values=self._combo_values, state="readonly", width=30)
        self.type_cb.pack(side="left")
        self.type_cb.bind("<<ComboboxSelected>>", lambda _e: self._on_type_change())
        self.custom_type_entry = ttk.Entry(trow, textvariable=self.custom_type_var, width=28)
        self.custom_type_entry.bind("<FocusOut>", lambda _e: self._on_type_change())

        self.type_note_lbl = tk.Label(body, textvariable=self.type_note_var, bg=UI_BG, fg="#374151", font=("Segoe UI", 8), anchor="w", justify="left", wraplength=660)
        self.type_note_lbl.grid(row=5, column=1, sticky="ew", padx=(8, 0), pady=(0, 4))

        ttk.Label(body, text="Skills & Tools *:", font=("Segoe UI", 9, "bold")).grid(row=6, column=0, sticky="nw", pady=4)
        self.caps_box = ttk.Frame(body)
        self.caps_box.grid(row=6, column=1, sticky="ew", padx=(8, 0), pady=(2, 4))
        self.caps_box.columnconfigure(0, weight=1)
        self.caps_grid = ttk.Frame(self.caps_box)
        self.caps_grid.pack(fill="x")
        self.caps_grid.columnconfigure(0, weight=1)
        self.caps_grid.columnconfigure(1, weight=1)

        self.ide_row = ttk.Frame(self.caps_box)
        ttk.Label(self.ide_row, text="IDE / Editor:", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 6))
        self.ide_var = tk.StringVar(value="Embedded Cline / CLI (Built-in)")
        self.ide_cb = ttk.Combobox(self.ide_row, textvariable=self.ide_var, state="readonly", width=40)
        self.ide_cb.pack(side="left", fill="x", expand=True)
        self.ide_cb.bind("<<ComboboxSelected>>", lambda _e: self._update_download_summary())

        self.auto_install_var = tk.BooleanVar(value=True)
        self.dl_status_var = tk.StringVar(value="")
        self.dl_row = ttk.Frame(self.caps_box)
        self.auto_install_chk = ttk.Checkbutton(
            self.dl_row, text="Install missing selected tools", variable=self.auto_install_var,
        )
        self.auto_install_chk.pack(side="left")
        self.dl_status_lbl = tk.Label(self.dl_row, textvariable=self.dl_status_var, bg=UI_BG, fg="#1e3a8a", font=("Segoe UI", 8), anchor="w", justify="left", wraplength=480)
        self.dl_status_lbl.pack(side="left", fill="x", expand=True, padx=(8, 0))

        ttk.Label(body, text="High-Level Summary *:", font=("Segoe UI", 9, "bold")).grid(row=7, column=0, sticky="nw", pady=4)
        self.summary_txt = tk.Text(body, height=4, wrap="word", font=("Segoe UI", 9), bg=UI_CARD_BG, fg="#000000", bd=1, relief="sunken")
        self.summary_txt.grid(row=7, column=1, sticky="nsew", padx=(8, 0), pady=4)
        body.rowconfigure(7, weight=1)

        tk.Label(body, textvariable=self.err_var, fg="#c62828", bg=UI_BG, font=("Segoe UI", 9, "bold"), anchor="w").grid(row=8, column=0, columnspan=2, sticky="ew", pady=(4, 2))
        fbar = ttk.Frame(self)
        fbar.pack(fill="x", pady=(6, 0))
        ttk.Button(fbar, text="Cancel", command=self._on_cancel).pack(side="right")
        self.create_only_btn = ttk.Button(fbar, text="Create Without Cline", command=lambda: self._submit(launch_cline=False))
        self.create_only_btn.pack(side="right", padx=(0, 6))
        self.create_btn = tk.Button(fbar, text="Create & Onboard with Cline", command=lambda: self._submit(launch_cline=True), font=("Segoe UI", 9, "bold"), bg="#1f6feb", fg="#ffffff", activebackground="#1a5bc4", activeforeground="#ffffff", relief="raised", bd=1, padx=12, pady=3, cursor="hand2")
        self.create_btn.pack(side="right", padx=(0, 6))

    def _effective_project_type(self) -> str:
        sel = (self.type_var.get() or "").strip()
        return (self.custom_type_var.get() or "").strip() if sel == self.CUSTOM_TYPE_OPTION else sel

    def _browse_folder(self) -> None:
        init_d = self.dir_var.get().strip() or str(bk.PROJECTS_ROOT if self.kind_var.get() == "portfolio" else bk.DEV_ROOT)
        d = filedialog.askdirectory(parent=self.winfo_toplevel(), title="Select Project / Application Folder", initialdir=init_d)
        if d:
            self.dir_var.set(d)
            if not self.name_var.get().strip():
                self.name_var.set(Path(d).name)
            self._run_folder_scan(auto_pick_type=True)

    def _open_existing(self) -> None:
        if callable(self._on_open_existing) and self.dir_var.get().strip():
            self._on_open_existing(self.dir_var.get().strip())

    def _sync_kind_and_scan(self) -> None:
        if hasattr(self, "_parent_wrap"):
            if self.kind_var.get() == "portfolio" and len(self._parent_map) > 1:
                if not self._parent_wrap.winfo_manager():
                    self._parent_wrap.pack(side="left")
            else:
                if self._parent_wrap.winfo_manager():
                    self._parent_wrap.pack_forget()
        self._run_folder_scan()

    def _rebuild_capability_choices(self, ptype: str, *, detected_stacks: list[str] | None = None) -> None:
        """Render context-filtered Skills & Tools checkboxes with live Installed vs. 1 Curated FOSS Download badges."""
        for ch in list(self.caps_grid.winfo_children()):
            try:
                ch.destroy()
            except Exception:
                pass
        self._cap_vars.clear()
        self._cap_items.clear()
        choices = bk.list_capability_choices_for_type(ptype)
        det_low = {str(s).strip().lower() for s in (detected_stacks or ())}
        for idx, item in enumerate(choices):
            cid = str(item["id"])
            auto_chk = bool(item.get("default", False))
            if det_low:
                if cid == "python" and "python" in det_low:
                    auto_chk = True
                elif cid == "nodejs" and any(k in det_low for k in ("nodejs", "javascript", "typescript")):
                    auto_chk = True
                elif cid in ("php", "xampp_stack", "wp_cli") and any(k in det_low for k in ("php", "wordpress")):
                    auto_chk = True
                elif cid == "csharp" and any(k in det_low for k in ("c#", ".net", "csharp")):
                    auto_chk = True
                elif cid == "cpp" and any(k in det_low for k in ("c++", "cpp", "c / c++")):
                    auto_chk = True
                elif cid == "java" and "java" in det_low:
                    auto_chk = True
                elif cid in ("ps_winrm", "powershell") and "powershell" in det_low:
                    auto_chk = True
                elif cid == "excel_vba" and any(k in det_low for k in ("vba", "excel")):
                    auto_chk = True
            bv = tk.BooleanVar(value=auto_chk)
            self._cap_vars[cid] = bv
            self._cap_items[cid] = item
            badge = f" [\u2713 {item['detected_detail']}]" if item.get("installed") else f" [\u2b07 {item.get('install_label') or 'Optional'}]"
            cb = ttk.Checkbutton(
                self.caps_grid, text=f"{item['label']}{badge}", variable=bv,
                command=self._update_download_summary,
            )
            cb.grid(row=idx // 2, column=idx % 2, sticky="w", padx=(0, 8), pady=1)

        self._ide_map.clear()
        if ptype in ("Software Application", "WordPress & Websites"):
            ides = bk.detect_installed_ides()
            ide_opts: list[str] = []
            installed_ids = {i["id"] for i in ides}
            for i in ides:
                lbl = f"{i['name']} (\u2713 {'Built-in' if i['id'] == 'cline' else 'Installed'})"
                ide_opts.append(lbl)
                self._ide_map[lbl] = (i["name"], None)
            for opt_id, opt_name, inst_lbl in (
                ("netbeans", "Apache NetBeans", "Install Apache NetBeans (FOSS)"),
                ("vscode", "VS Code", "Install VS Code"),
            ):
                if opt_id not in installed_ids:
                    lbl = f"{opt_name} (\u2b07 {inst_lbl})"
                    ide_opts.append(lbl)
                    self._ide_map[lbl] = (opt_name, {"id": opt_id, "label": opt_name, "install_kind": "pkg_mgr", "install_id": opt_id, "install_label": inst_lbl})
            self.ide_cb.configure(values=ide_opts)
            if self.ide_var.get() not in self._ide_map and ide_opts:
                self.ide_var.set(ide_opts[0])
            if not self.ide_row.winfo_manager():
                self.ide_row.pack(fill="x", pady=(4, 2))
        else:
            if self.ide_row.winfo_manager():
                self.ide_row.pack_forget()
            self.ide_var.set("Embedded Cline / CLI")
        self._update_download_summary()
    def _collect_selected_capabilities(self) -> dict[str, Any]:
        sel_ids: list[str] = []
        skills: list[str] = []
        tools: list[str] = []
        mcps: list[str] = []
        subcats: list[str] = []
        missing: list[dict[str, Any]] = []
        for cid, bv in self._cap_vars.items():
            if not bv.get():
                continue
            item = self._cap_items.get(cid) or {}
            sel_ids.append(cid)
            for s in (item.get("skills") or ()):
                if s not in skills:
                    skills.append(s)
            for t in (item.get("tools") or ()):
                if t not in tools:
                    tools.append(t)
            for m in (item.get("mcps") or ()):
                if m not in mcps:
                    mcps.append(m)
            sc_v = str(item.get("subcat") or "").strip()
            if sc_v and sc_v not in subcats:
                subcats.append(sc_v)
            if not item.get("installed") and item.get("install_kind") != "builtin":
                missing.append(dict(item))
        ide_sel = self.ide_var.get().strip()
        ide_name, ide_dl = self._ide_map.get(ide_sel, ("Embedded Cline / CLI", None))
        if ide_dl is not None:
            missing.append(ide_dl)
        return {
            "selected_capabilities": sel_ids,
            "selected_skills": skills,
            "selected_tools": tools,
            "selected_mcps": mcps,
            "subcategories": subcats,
            "preferred_ide": ide_name,
            "missing_downloads": missing,
        }

    def _update_download_summary(self) -> None:
        info = self._collect_selected_capabilities()
        miss = info["missing_downloads"]
        if miss:
            names = ", ".join(m.get("install_label") or m.get("label") or "" for m in miss[:3])
            more = f" (+{len(miss) - 3} more)" if len(miss) > 3 else ""
            self.dl_status_var.set(f"Will offer/install: {names}{more}")
            if not self.dl_row.winfo_manager():
                self.dl_row.pack(fill="x", pady=(2, 0))
        else:
            self.dl_status_var.set("All selected tools are already installed locally.")
            if self.dl_row.winfo_manager():
                self.dl_row.pack_forget()

    def _on_type_change(self) -> None:
        sel = (self.type_var.get() or "").strip()
        if sel == self.CUSTOM_TYPE_OPTION:
            if not self.custom_type_entry.winfo_manager():
                self.custom_type_entry.pack(side="left", padx=(8, 0), fill="x", expand=True)
            self.type_note_var.set("Custom Project Type: pick any baseline Skills & Tools below; Cline will research & propose extra FOSS Skills/Tools via Web Search.")
            self.type_note_lbl.configure(fg="#92400e")
        else:
            if self.custom_type_entry.winfo_manager():
                self.custom_type_entry.pack_forget()
            self.type_note_var.set(f"Project Type '{sel}': select the Skills & Tools needed below (already-installed tools are auto-detected).")
            self.type_note_lbl.configure(fg="#166534")
        sc = self._run_folder_scan()
        self._rebuild_capability_choices(sel, detected_stacks=list(sc.get("detected_stacks") or []))

    def _run_folder_scan(self, *, auto_pick_type: bool = False) -> dict[str, Any]:
        pdir = self.dir_var.get().strip()
        is_sa = (self.kind_var.get() == "standalone")
        pt = self._effective_project_type()
        sc = bk.inspect_folder_for_project_details(pdir, ("" if auto_pick_type else pt), summary=self.summary_txt.get("1.0", "end-1c").strip(), is_standalone_app=is_sa)
        self._last_scan = sc
        if auto_pick_type and sc.get("suggested_project_type") and sc["suggested_project_type"] in self._types_list:
            self.type_var.set(sc["suggested_project_type"])
            sc = bk.inspect_folder_for_project_details(pdir, sc["suggested_project_type"], is_standalone_app=is_sa)
            self._last_scan = sc
        if self.open_existing_btn.winfo_manager():
            self.open_existing_btn.pack_forget()
        if not pdir:
            self.scan_bar.configure(bg="#eef6ff"); self.scan_lbl.configure(bg="#eef6ff", fg="#1e3a8a")
            self.scan_var.set("Choose a new or existing folder. Existing files will be scanned automatically by Cline.")
        elif sc.get("already_initialized"):
            self.scan_bar.configure(bg="#fef3c7"); self.scan_lbl.configure(bg="#fef3c7", fg="#92400e")
            self.scan_var.set("This folder already has Project.md, .clinerules & .clineignore. Open it directly or re-onboard.")
            if callable(self._on_open_existing):
                self.open_existing_btn.pack(side="right", padx=6, pady=3)
        elif sc.get("has_content"):
            stks = ", ".join(sc.get("detected_stacks") or []) or "general files"
            gh = f" | Git: {sc['github_repo_url']}" if sc.get("github_repo_url") else ""
            self.scan_bar.configure(bg="#eef6ff"); self.scan_lbl.configure(bg="#eef6ff", fg="#1e3a8a")
            self.scan_var.set(f"Existing content detected ({sc['file_count']} items; stacks: {stks}; IDE: {sc['preferred_ide']}{gh}). Cline will scan existing functionality and auto-fill Project Details.")
        else:
            self.scan_bar.configure(bg="#ecfdf5"); self.scan_lbl.configure(bg="#ecfdf5", fg="#166534")
            self.scan_var.set("New / empty folder — ready to initialize baseline living docs and launch Cline onboarding.")
        return sc

    def _submit(self, *, launch_cline: bool = True) -> None:
        self.err_var.set("")
        pdir, pname, pt = self.dir_var.get().strip(), self.name_var.get().strip(), self._effective_project_type()
        is_custom = (self.type_var.get().strip() == self.CUSTOM_TYPE_OPTION)
        summary = self.summary_txt.get("1.0", "end-1c").strip()
        if not pdir:
            if pname and self.kind_var.get() == "portfolio":
                pdir = str(bk.PROJECTS_ROOT / bk.sanitize_task_name(pname))
                self.dir_var.set(pdir)
            else:
                self.err_var.set("Please choose a Project Folder (click Browse...).")
                return
        if not pname:
            pname = Path(pdir).name or "New Project"
            self.name_var.set(pname)
        if not pt:
            self.err_var.set("Please enter a name for the new custom Project Type.")
            return
        if not summary:
            self.err_var.set("Please enter a brief High-Level Summary so Cline understands your goals.")
            return
        is_sa = (self.kind_var.get() == "standalone")
        sc = bk.inspect_folder_for_project_details(pdir, pt, summary=summary, is_standalone_app=is_sa)
        cap_info = self._collect_selected_capabilities()
        self._on_confirm({
            "project_dir": pdir, "name": pname, "project_type": pt,
            "parent_project_id": (None if is_sa else self._parent_map.get(self.parent_var.get())),
            "is_custom_type": is_custom or bool(sc.get("custom_type_needs_provisioning")),
            "is_standalone_app": is_sa, "summary": summary, "scan": sc, "launch_cline": bool(launch_cline),
            "auto_install_missing": bool(self.auto_install_var.get()),
            **cap_info,
        })


# ===========================================================================
# Built-In First-Run Setup Wizard (absorbed from hub_setup_ui.py)
# ===========================================================================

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

import storage as _hp

messagebox = centered_messagebox

IS_WINDOWS = sys.platform == "win32"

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
    import workspace as proj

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
    import workspace as proj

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
    import workspace as proj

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
    import storage as hdb

    root = Path(work_root).resolve()
    inst = _hp.get_install_root().resolve()
    if root == inst:
        return False
    dst_db = root / "Data" / "hub.db"
    src_db = inst / "Data" / "hub.db"
    if dst_db.is_file() or (not src_db.is_file()):
        return False
    try:
        import sqlite3 as _sq
        _con_ro = _sq.connect(f"file:{src_db.as_posix()}?mode=ro", uri=True, timeout=2.0)
        _con_ro.row_factory = _sq.Row
        try:
            src_slots = [dict(r) for r in _con_ro.execute("SELECT * FROM llms ORDER BY slot ASC").fetchall()]
        finally:
            _con_ro.close()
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
    import storage as hdb
    import workspace as inst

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
        import llm as pllm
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
            import llm as pllm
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
        import llm as pllm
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
    import workspace as inst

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
    import storage as hdb
    import mcp as hdocs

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
    for helper in ("mcp.py", "storage.py", "models.py", "gemini_relay_node.cjs"):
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
    import storage as hdb
    import storage as hv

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
    import llm as ldisc
    import workspace as proj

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
    import workspace as bk
    import cline as dbg_tools
    import mcp as hdocs
    import llm as pllm
    import mcp as hws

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
    import workspace as inst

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

        import workspace as _proj_init
        eff_app_dir = initial_dir or str(default_install_dir())
        self._custom_project_types: list[str] = []
        try:
            db_cand = Path(eff_app_dir) / "Data" / "hub.db"
            if db_cand.is_file():
                import storage as _hdb_init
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

        import workspace as _proj_ui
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
        import workspace as had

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
        import llm as pllm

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
                import workspace as inst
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
                import llm as ldisc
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
            import llm as ldisc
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
                import llm as pllm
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
                import llm as pllm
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
            import workspace as inst
            import llm as pllm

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
            import llm as ldisc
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
            import llm as pllm
            pref_m = self.existing_local_llm_model_var.get().strip()
            cfg_res = pllm.configure_existing_local_llm_dir(tdir, folder, preferred_model=pref_m)
            if not cfg_res.get("ok"):
                return None, "", str(cfg_res.get("detail") or "Selected folder does not contain a valid LocalLLM server.")
            if not cfg_res.get("slot1_cfg"):
                return None, "", "No .gguf models were found in the selected LocalLLM folder. Add a .gguf model or use 'Deploy LocalLLM & Download Model'."
            return dict(cfg_res["slot1_cfg"]), "", ""
        if mode == "local_llm":
            tdir = Path(self.dir_var.get().strip() or str(default_install_dir())).resolve()
            import llm as pllm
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
        import workspace as proj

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
        import workspace as proj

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
        import workspace as proj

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
            choice = show_centered_dialog(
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
            import llm as pllm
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
                import llm as pllm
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
                import llm as pllm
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
                import llm as pllm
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
                        import llm as _pllm_p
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


# ===========================================================================
# Project Explorer & Console Setup Panel (absorbed from hub_console_setup_ui.py)
# ===========================================================================

import datetime as _dt
import re
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, font as tkfont, ttk
from typing import Any, Callable

import workspace as bk
import cline as hpb
import workspace as proj

messagebox = centered_messagebox

PANE_EN_BG = "#ffffff"
PANE_DIS_BG = "#dcdcdc"
PANE_EN_FG = "#000000"
PANE_DIS_FG = "#666666"
BRAG_HEX = {"green": "#1e7a46", "amber": "#b45309", "red": "#c62828"}
PLATFORMS = tuple(sorted(proj.PLATFORM_TEMPLATE_DIRS.keys(), key=lambda s: s.lower()))
STANDARD_ITEM_TEMPLATE = "(Standard Form — No Playbook)"


class SharedConsoleSetupForm(tk.Frame):
    """Two-pane master-detail Project Explorer for AI Primer Agent."""

    def __init__(
        self,
        parent: tk.Misc,
        app: Any,
        *,
        edition: str = "pro",
        initial_state: dict[str, Any] | None = None,
        fetch_models_fn: Callable[..., tuple[bool, list[str], str]],
        pick_best_model_fn: Callable[[Path], dict[str, Any] | None],
        detect_os_fn: Callable[[], str],
        on_verify_llm: Callable[[dict[str, Any], str], tuple[bool, str]] | None = None,
        on_verify_workspace: Callable[[dict[str, Any]], tuple[bool, str]] | None = None,
        on_verify_project: Callable[[dict[str, Any]], tuple[bool, str]] | None = None,
        on_verify_task: Callable[[dict[str, Any]], tuple[bool, str]] | None = None,
        on_open_cline: Callable[[], None] | None = None,
        on_saved: Callable[[], None] | None = None,
        on_back: Callable[[], None] | None = None,
        on_gate_change: Callable[[bool, list[str]], None] | None = None,
        external_launch_btn: tk.Widget | None = None,
        is_llm_online_fn: Callable[[], bool] | None = None,
        on_open_admin_llm: Callable[[], None] | None = None,
        on_open_admin_workspaces: Callable[[], None] | None = None,
        on_open_projects_tab: Callable[[], None] | None = None,
        on_soft_delete: Callable[[str, dict[str, Any]], None] | None = None,
        on_restore_deleted: Callable[[str, dict[str, Any]], None] | None = None,
        on_permanent_delete: Callable[[str, dict[str, Any]], None] | None = None,
        on_send_to_cline: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None,
        hidden_items_init: list[dict[str, Any]] | None = None,
        app_root: Path | None = None,
        on_add_subproject: Callable[[], None] | None = None,
        on_open_subproject: Callable[[str], None] | None = None,
        on_build_standalone_exe: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        super().__init__(parent, bg=UI_BG, bd=1, relief="groove")
        self._app = app
        self._edition = (edition or "pro").strip().lower()
        self._app_root = Path(app_root) if app_root else Path(getattr(app, "_app_root", Path.cwd()))
        self._fetch_models = fetch_models_fn
        self._pick_best = pick_best_model_fn
        self._detect_os = detect_os_fn
        self._on_verify_llm = on_verify_llm
        self._on_verify_workspace = on_verify_workspace
        self._on_verify_project = on_verify_project
        self._on_verify_task = on_verify_task
        self._on_open_cline = on_open_cline or on_saved or (lambda: None)
        self._on_back = on_back
        self._on_gate_change = on_gate_change
        self.launch_cline_btn = external_launch_btn
        self._is_llm_online_fn = is_llm_online_fn
        self._on_open_admin_llm = on_open_admin_llm
        self._on_open_admin_workspaces = on_open_admin_workspaces
        self._on_open_projects_tab = on_open_projects_tab
        self._on_soft_delete = on_soft_delete
        self._on_restore_deleted = on_restore_deleted
        self._on_permanent_delete = on_permanent_delete
        self._on_send_to_cline = on_send_to_cline
        self._on_add_subproject = on_add_subproject
        self._on_open_subproject = on_open_subproject
        self._on_build_standalone_exe = on_build_standalone_exe
        self._last_sent_export: dict[str, Any] | None = None
        self.enhancements_panel = None

        self._fetch_gen = 0
        self._debounce_id: str | None = None
        self._loading = True
        self._selected_node_id: str = "project"
        self._suppress_tree_select: bool = False
        self._ignore_tree_select_iid: str | None = None
        self._visible_card_key: str | None = None
        self._key_fields_unlocked: dict[str, bool] = {"project": False, "workspace": False}
        self._node_meta: dict[str, dict[str, Any]] = {}
        self._show_hidden: bool = False
        self._show_closed: bool = False
        self._hidden_branches: set[str] = set()
        self._hidden_items: list[dict[str, Any]] = list(hidden_items_init or [])
        self._panel_errors: dict[str, str] = {}
        self._panel_success: dict[str, str] = {}
        for hi in self._hidden_items:
            if hi.get("kind") in ("project", "workspace", "task") and not hi.get("task_uid"):
                self._hidden_branches.add(str(hi["kind"]))

        st = dict(initial_state) if isinstance(initial_state, dict) else {}
        self._init_state = st
        v_init = dict(st.get("verified") or {})
        self.verified: dict[str, bool] = {
            "llm": bool(v_init.get("llm", False)),
            "workspace": bool(v_init.get("workspace", False)),
            "project": bool(v_init.get("project", False)),
            "task": bool(v_init.get("task", False)),
        }
        ws_init = dict(st.get("workspace") or {})
        self._services: list[dict[str, Any]] = hpb.normalize_service_entries(ws_init.get("services") or [])
        raw_conns = ws_init.get("connections")
        if raw_conns is not None and len(raw_conns) > 0:
            self._connections: list[dict[str, Any]] = hpb.normalize_connection_entries(raw_conns)
        else:
            self._connections = hpb.default_connections_for_workspace(
                str(ws_init.get("os_type") or detect_os_fn()),
                is_remote=hpb.is_remote_workspace_host(str(ws_init.get("host") or ""), str(ws_init.get("protocol") or "")),
            )
        self._subprojects: list[dict[str, Any]] = list(st.get("subprojects") or [])
        self._tasks: list[dict[str, Any]] = list(st.get("tasks") or [])
        # Filter previously removed/hidden tasks, services & folders persisted in self._hidden_items across restarts
        hidden_task_uids = {str(hi.get("task_uid") or "") for hi in self._hidden_items if hi.get("kind") == "task" and hi.get("task_uid")}
        hidden_task_db_ids = {int(hi["db_id"]) for hi in self._hidden_items if hi.get("kind") == "task" and hi.get("db_id") is not None}
        hidden_enh_ids = {int(hi["enh_id"]) for hi in self._hidden_items if hi.get("kind") == "task" and hi.get("enh_id") is not None}
        for t_rec in self._tasks:
            if (
                str(t_rec.get("uid") or "") in hidden_task_uids
                or (t_rec.get("db_id") is not None and int(t_rec["db_id"]) in hidden_task_db_ids)
                or (t_rec.get("enh_id") is not None and int(t_rec["enh_id"]) in hidden_enh_ids)
            ):
                t_rec["hidden"] = True
        hidden_svcs = {
            (str((hi.get("service") or {}).get("name") or hi.get("label") or "").strip().lower(), int((hi.get("service") or {}).get("port") or 0))
            for hi in self._hidden_items if hi.get("kind") == "service"
        }
        if hidden_svcs:
            self._services = [
                sv for sv in self._services
                if (str(sv.get("name") or "").strip().lower(), int(sv.get("port") or 0)) not in hidden_svcs
            ]
        hidden_flds_by_parent: dict[str, set[str]] = {}
        for hi in self._hidden_items:
            if hi.get("kind") == "folder":
                hp_p = str(hi.get("path") or hi.get("label") or "").strip().lower().rstrip("\\/")
                if hp_p:
                    hidden_flds_by_parent.setdefault(str(hi.get("parent") or "workspace"), set()).add(hp_p)
        if hidden_flds_by_parent:
            if "workspace" in hidden_flds_by_parent and isinstance(st.get("workspace"), dict):
                st["workspace"] = dict(st["workspace"], folders=[
                    f for f in (st["workspace"].get("folders") or [])
                    if str(f).strip().lower().rstrip("\\/") not in hidden_flds_by_parent["workspace"]
                ])
            if "project" in hidden_flds_by_parent and isinstance(st.get("project"), dict):
                st["project"] = dict(st["project"], extra_folders=[
                    f for f in (st["project"].get("extra_folders") or [])
                    if str(f).strip().lower().rstrip("\\/") not in hidden_flds_by_parent["project"]
                ])
            if "task" in hidden_flds_by_parent:
                for t_rec in self._tasks:
                    t_rec["folders"] = [
                        f for f in (t_rec.get("folders") or [])
                        if str(f).strip().lower().rstrip("\\/") not in hidden_flds_by_parent["task"]
                    ]
        if not self._tasks and (st.get("task") or {}).get("title"):
            t0 = dict(st["task"])
            self._tasks.append({
                "uid": "task_0",
                "db_id": t0.get("id"),
                "title": str(t0.get("title") or ""),
                "parent_kind": "project",
                "parent_iid": "project",
                "parent_task_id": t0.get("parent_task_id"),
                "workspace_id": t0.get("workspace_id"),
                "task_dir": str(t0.get("task_dir") or ""),
                "folders": list(t0.get("folders") or []),
                "fields": dict(t0.get("fields") or {}),
                "hidden": False,
            })
        self._active_task_uid: str | None = self._tasks[0]["uid"] if self._tasks else None
        self._creating_new_task: bool = False
        self._task_parent_ctx: dict[str, Any] = {"kind": "project", "iid": "project", "label": "Project"}
        self._svc_map: dict[str, dict[str, Any]] = {}
        self._conn_map: dict[str, dict[str, Any]] = {}
        self._proj_tpl_map: dict[str, dict[str, Any]] = {}
        self._task_tpl_map: dict[str, dict[str, Any]] = {}
        self._active_proj_tpl: dict[str, Any] | None = None
        self._active_task_tpl: dict[str, Any] | None = None
        self._proj_field_widgets: dict[str, tuple[dict[str, Any], Any]] = {}
        self._task_field_widgets: dict[str, tuple[dict[str, Any], Any]] = {}
        self._proj_saved_values: dict[str, str] = dict((st.get("project") or {}).get("fields") or {})
        self._task_saved_values: dict[str, str] = dict((st.get("task") or {}).get("fields") or {})
        self._cap_bars: dict[str, dict[str, Any]] = {}
        self._cap_data: dict[str, dict[str, Any]] = {}
        self._oi_probe_cache: dict[tuple[str, str], dict[str, Any]] = {}
        self._syncing_scope_txt: bool = False
        self._pending_attachments: dict[str, dict[str, list[str]]] = {
            sk: {"skills": [], "tools": [], "templates": []} for sk in ("project", "workspace", "task")
        }

        self._init_pane_styles()
        self._tree_icons: dict[str, tk.PhotoImage] = self._build_tree_icons()
        self._build_ui()
        self._loading = False
        self._update_gate_state()
        self.refresh_hierarchy_tree(select_id=self._default_initial_node())
        if not getattr(self._app, "_start_hidden", False):
            self._refresh_models_now()

    def _default_initial_node(self) -> str:
        for k in ("llm", "workspace", "project", "task"):
            if not self.verified.get(k):
                return k
        return "project"

    def _init_pane_styles(self) -> None:
        st = ttk.Style(self)
        for prefix, bg, fg in (("EnabledPane", PANE_EN_BG, PANE_EN_FG), ("DisabledPane", PANE_DIS_BG, PANE_DIS_FG)):
            try:
                st.configure(f"{prefix}.TLabelframe", background=bg, foreground=fg)
                st.configure(f"{prefix}.TLabelframe.Label", background=bg, foreground=fg, font=("Segoe UI", 9, "bold"))
                st.configure(f"{prefix}.TFrame", background=bg)
                st.configure(f"{prefix}.TLabel", background=bg, foreground=fg)
                st.configure(f"{prefix}.TCheckbutton", background=bg, foreground=fg)
            except tk.TclError:
                pass
        try:
            st.configure(
                "ProjectSetup.Treeview",
                background="#ffffff",
                fieldbackground="#ffffff",
                foreground="#1f2937",
                rowheight=26,
                font=("Segoe UI", 9),
                borderwidth=0,
                indent=20,
            )
            st.map(
                "ProjectSetup.Treeview",
                background=[("selected", "#dbeafe")],
                foreground=[("selected", "#000000")],
            )
            st.configure(
                "ProjectSetup.Treeview.Heading",
                background="#e8e8e8",
                foreground="#111827",
                font=("Segoe UI", 9, "bold"),
                relief="flat",
                padding=(6, 4),
            )
        except tk.TclError:
            pass

    def _build_tree_icons(self) -> dict[str, tk.PhotoImage]:
        """Build crisp 16x16 flat native Tk PhotoImage icons for the Project Hierarchy tree."""
        def _render(grid: list[str], palette: dict[str, str]) -> tk.PhotoImage:
            img = tk.PhotoImage(width=16, height=16, master=self)
            for y, row in enumerate(grid):
                for x, ch in enumerate(row):
                    col = palette.get(ch)
                    if col:
                        img.put(col, (x, y))
            return img

        # Crisp flat Project (blue folder with tab)
        proj_grid = [
            "................",
            "................",
            "..OOOOO.........",
            ".ObbbbBO........",
            ".ObbbbBBOOOOOO..",
            ".ObbbbbbbbbbbBO.",
            ".ObbbbbbbbbbbBO.",
            ".ObbWWbbbbbbbBO.",
            ".ObbWWbbbbbbbBO.",
            ".ObbbbbbbbbbbBO.",
            ".ObbbbbbbbbbbBO.",
            ".ObbbbbbbbbbbBO.",
            "..OOOOOOOOOOOO..",
            "................",
            "................",
            "................",
        ]
        # Crisp flat Workspace (monitor + stand)
        ws_grid = [
            "................",
            "................",
            ".OOOOOOOOOOOOOO.",
            ".OssssssssssssO.",
            ".OsccccccccccsO.",
            ".OscWccccccccsO.",
            ".OscWWcccccccsO.",
            ".OsccccccccccsO.",
            ".OsccccccccccsO.",
            ".OssssssssssssO.",
            ".OOOOOOOOOOOOOO.",
            "......OOOO......",
            "......OOOO......",
            "....OOOOOOOO....",
            "................",
            "................",
        ]
        # Crisp flat Service (stacked server/service box with green active LED)
        svc_grid = [
            "................",
            "................",
            "..OOOOOOOOOOOO..",
            "..OllllllllllO..",
            "..OlGGllsssssO..",
            "..OllllllllllO..",
            "..OOOOOOOOOOOO..",
            "................",
            "..OOOOOOOOOOOO..",
            "..OllllllllllO..",
            "..OlGGllsssssO..",
            "..OllllllllllO..",
            "..OOOOOOOOOOOO..",
            "................",
            "................",
            "................",
        ]
        # Crisp flat Folder (warm gold folder silhouette)
        fld_grid = [
            "................",
            "................",
            "..OOOOO.........",
            ".OyyyyyO........",
            ".OyyyyyyOOOOOO..",
            ".OyyyyyyyyyyyYO.",
            ".OyyyyyyyyyyyYO.",
            ".OyyyyyyyyyyyYO.",
            ".OyyyyyyyyyyyYO.",
            ".OyyyyyyyyyyyYO.",
            ".OyyyyyyyyyyyYO.",
            ".OyyyyyyyyyyyYO.",
            "..OOOOOOOOOOOO..",
            "................",
            "................",
            "................",
        ]
        # Crisp flat Task (checklist card with green checkmark)
        tsk_grid = [
            "................",
            "...OOOOOOOOOO...",
            "..OwwwwwwwwwwO..",
            "..OwwwwwwwwwwO..",
            "..OwGGwssssswO..",
            "..OwwwwwwwwwwO..",
            "..OwGGwssssswO..",
            "..OwwwwwwwwwwO..",
            "..OwwwwwGwwwwO..",
            "..OwwwwGGwwwwO..",
            "..OwwGwGwwwwwO..",
            "..OwwwGGwwwwwO..",
            "..OwwwwwwwwwwO..",
            "...OOOOOOOOOO...",
            "................",
            "................",
        ]
        # Crisp Error Report icon (crimson badge with white '!')
        err_grid = [
            "................",
            "....OOOOOOOO....",
            "..OOrrrrrrrrOO..",
            ".OrrrrrrrrrrrrO.",
            ".OrrrrrWWrrrrrO.",
            ".OrrrrrWWrrrrrO.",
            ".OrrrrrWWrrrrrO.",
            ".OrrrrrWWrrrrrO.",
            ".OrrrrrWWrrrrrO.",
            ".OrrrrrrrrrrrrO.",
            ".OrrrrrWWrrrrrO.",
            ".OrrrrrWWrrrrrO.",
            "..OOrrrrrrrrOO..",
            "....OOOOOOOO....",
            "................",
            "................",
        ]
        # Crisp Enhancement Request icon (indigo/blue badge with white '+')
        enh_grid = [
            "................",
            "....OOOOOOOO....",
            "..OObbbbbbbbOO..",
            ".ObbbbbbbbbbbbO.",
            ".ObbbbbWWbbbbbO.",
            ".ObbbbbWWbbbbbO.",
            ".ObbWWWWWWWWbbO.",
            ".ObbWWWWWWWWbbO.",
            ".ObbbbbWWbbbbbO.",
            ".ObbbbbWWbbbbbO.",
            ".ObbbbbbbbbbbbO.",
            ".ObbbbbbbbbbbbO.",
            "..OObbbbbbbbOO..",
            "....OOOOOOOO....",
            "................",
            "................",
        ]
        # Crisp muted Hidden item (soft grey slashed circle)
        hid_grid = [
            "................",
            "................",
            ".....OOOOOO.....",
            "...OOllllllOO...",
            "..OllOlllllllO..",
            "..OlllOllllllO..",
            ".OlllllOllllllO.",
            ".OllllllOlllllO.",
            ".OlllllllOllllO.",
            ".OllllllllOlllO.",
            "..OllllllllOllO.",
            "..OlllllllllOlO.",
            "...OOllllllOO...",
            ".....OOOOOO.....",
            "................",
            "................",
        ]
        try:
            return {
                "project": _render(proj_grid, {"O": "#1d4ed8", "b": "#93c5fd", "B": "#60a5fa", "W": "#eff6ff"}),
                "workspace": _render(ws_grid, {"O": "#334155", "s": "#e2e8f0", "c": "#cbd5e1", "W": "#ffffff"}),
                "service": _render(svc_grid, {"O": "#475569", "l": "#f1f5f9", "s": "#94a3b8", "G": "#1e7a46"}),
                "folder": _render(fld_grid, {"O": "#b45309", "y": "#fde68a", "Y": "#f59e0b"}),
                "task": _render(tsk_grid, {"O": "#334155", "w": "#ffffff", "s": "#94a3b8", "G": "#1e7a46"}),
                "error": _render(err_grid, {"O": "#991b1b", "r": "#dc2626", "W": "#ffffff"}),
                "enhancement": _render(enh_grid, {"O": "#1e40af", "b": "#2563eb", "W": "#ffffff"}),
                "hidden": _render(hid_grid, {"O": "#9ca3af", "l": "#f3f4f6"}),
            }
        except tk.TclError:
            return {}

    def _init_vars(self) -> None:
        st = self._init_state
        llm, ws, prj, tsk = st["llm"], st["workspace"], st["project"], st["task"]

        self.pv = tk.StringVar(value=llm.get("provider", "openai"))
        self.uv = tk.StringVar(value=llm.get("base_url", "http://127.0.0.1:11438/v1"))
        self.mv = tk.StringVar(value=llm.get("model", ""))
        self.kv = tk.StringVar(value=llm.get("api_key", ""))
        self.mst_v = tk.StringVar(value="Models auto-refresh when Provider, Base URL, or API Key changes.")

        self.wn_v = tk.StringVar(value=ws.get("name", "localhost"))
        self.wh_v = tk.StringVar(value=ws.get("host", "127.0.0.1"))
        self.wo_v = tk.StringVar(value=ws.get("os_type") or self._detect_os())
        self.wp_v = tk.StringVar(value=ws.get("protocol", "local"))
        self.wpt_v = tk.StringVar(value=str(ws.get("port") or 0))
        self.wu_v = tk.StringVar(value=ws.get("url", ""))
        self.conn_choice_v = tk.StringVar(value="")
        self.conn_port_v = tk.StringVar(value="")
        self.svc_choice_v = tk.StringVar(value="")
        self.svc_port_v = tk.StringVar(value="")
        self.other_svc_name_v = tk.StringVar(value="")
        self.other_svc_port_v = tk.StringVar(value="0")
        for _v_add in (self.conn_choice_v, self.conn_port_v, self.svc_choice_v, self.svc_port_v, self.other_svc_name_v, self.other_svc_port_v):
            _v_add.trace_add("write", lambda *_a: self._sync_ws_add_btn_states())
        wf_list = [str(f).strip() for f in (ws.get("folders") or []) if str(f).strip()]
        self.wf_v = tk.StringVar(value="; ".join(wf_list))

        pdir_init = str(prj.get("folder") or "").strip()
        pname_init = str(prj.get("name") or "").strip() or (Path(pdir_init).name if pdir_init else "")
        self.pn_v = tk.StringVar(value=pname_init)
        self._custom_project_types: list[str] = bk.get_custom_project_types_db(
            db_path=getattr(self._app, "_db_path", None)
        )
        hi_init, subs_init = proj.normalize_project_type_and_subcategories(
            str(prj.get("project_type") or "IT Services"),
            prj.get("subcategories") or [],
        )
        self.pt_v = tk.StringVar(value=hi_init)
        self._proj_selected_subcats: list[str] = list(subs_init)
        self._proj_subcat_vars: dict[str, tk.BooleanVar] = {}
        self.p_standalone_v = tk.BooleanVar(value=bool(prj.get("is_standalone_app", False)))
        self.p_ide_v = tk.StringVar(value=str(prj.get("preferred_ide") or proj.PREFERRED_IDES[0]))
        self.p_scope_v = tk.StringVar(value=str(prj.get("scope_description") or ""))
        self.pd_v = tk.StringVar(value=pdir_init or str(self._app_root / "Projects" / (pname_init or "My Project")))
        self.pf_extra_v = tk.StringVar(value="; ".join(str(x).strip() for x in (prj.get("extra_folders") or []) if str(x).strip()))
        self.ptpl_v = tk.StringVar(value=str(prj.get("template_title") or ""))
        self.pg_url_v = tk.StringVar(value=str(prj.get("github_repo_url") or ""))
        self.pg_dir_v = tk.StringVar(value=str(prj.get("github_local_dir") or ""))
        self.pg_status_v = tk.StringVar(value="Configure GitHub Repo URL & Folder to sync and audit.")
        self.proj_ai_desc_v = tk.StringVar(value="")
        self.proj_ai_save_v = tk.BooleanVar(value=True)
        self.proj_ai_status_v = tk.StringVar(value="")

        self.tt_v = tk.StringVar(value=str(tsk.get("title") or ""))
        self.t_type_v = tk.StringVar(value=str(tsk.get("item_type") or "Task"))
        self.t_prio_v = tk.StringVar(value=str(tsk.get("priority") or "Medium"))
        init_st = str(tsk.get("status") or "Open")
        if init_st == "Blocked":
            init_st = "Failed"
        self.t_status_v = tk.StringVar(value=init_st if init_st in WORK_ITEM_STATUSES else "Open")
        init_sc_t = "Scheduled" if str(tsk.get("schedule_type") or "").strip().lower() == "scheduled" else "One-Off"
        self.t_sched_type_v = tk.StringVar(value=init_sc_t)
        init_cad = str(tsk.get("schedule_cadence") or "Daily").strip()
        self.t_sched_cad_v = tk.StringVar(value=init_cad if init_cad in TASK_SCHEDULE_CADENCES else "Daily")
        self.t_sched_time_v = tk.StringVar(value=str(tsk.get("schedule_time") or "").strip())
        areas_all = ("",) + tuple(bk.ENHANCEMENT_AREA_ELEMENTS.keys())
        init_area = str(tsk.get("app_area") or "")
        self.t_area_v = tk.StringVar(value=init_area if init_area in areas_all else "")
        self.t_elem_v = tk.StringVar(value=str(tsk.get("ui_element") or ""))
        self.t_dates_v = tk.StringVar(value="Created: (auto) | Closed: —")
        self.tpl_v = tk.StringVar(value=str(tsk.get("template_title") or ""))
        self.tf_v = tk.StringVar(value="; ".join(str(x).strip() for x in (tsk.get("folders") or []) if str(x).strip()))
        self.task_ai_desc_v = tk.StringVar(value="")
        self.task_ai_save_v = tk.BooleanVar(value=True)
        self.task_ai_status_v = tk.StringVar(value="")
        self.tg_v = tk.StringVar(value=str(self._task_saved_values.get("objective") or ""))
        self.ta_v = tk.StringVar(value=str(self._task_saved_values.get("acceptance") or ""))

    def _build_ui(self) -> None:
        self._init_vars()
        hdr = tk.Frame(self, bg=UI_HDR_BG, bd=1, relief="groove")
        hdr.pack(fill="x")
        self.explorer_hdr_lbl = tk.Label(
            hdr,
            text="Project Explorer",
            bg=UI_HDR_BG, fg="#000000", font=("Segoe UI", 9, "bold"), anchor="w", padx=10, pady=4,
        )
        self.explorer_hdr_lbl.pack(side="left", fill="x", expand=True)

        # Two-pane horizontal master-detail layout
        self._paned = tk.PanedWindow(self, orient="horizontal", sashwidth=6, sashrelief="raised", bg="#cccccc")
        self._paned.pack(fill="both", expand=True, padx=6, pady=6)

        # LEFT PANE: Direct hierarchy pane (no redundant 'Project Structure' caption frame) + uniform toolbar
        left = ttk.Frame(self._paned, padding=4)
        self._left_pane = left
        tb = ttk.Frame(left)
        tb.pack(fill="x", pady=(0, 6))
        tree_btn_font = tkfont.Font(root=self._app, family="Segoe UI", size=8, weight="bold")
        tree_caps = ("+ Workspace", "+ Service", "+ Folder", "+ Task", "+ Error / Enh", "Remove", "Restore", "Delete Forever", "Show Closed", "Hide Closed", "Show Removed", "Hide Removed")
        tree_col_min = max(self._spx(84), max(tree_btn_font.measure(c) for c in tree_caps) + self._spx(16))
        self._left_pane_min_w = max(self._spx(345), 4 * tree_col_min + self._spx(28))
        for col_i in range(4):
            tb.columnconfigure(col_i, weight=1, uniform="treebtn", minsize=tree_col_min)

        def _mk_tree_btn(text: str, cmd, row: int, col: int, state: str = "normal") -> tk.Button:
            b = tk.Button(
                tb, text=text, command=cmd, state=state,
                font=tree_btn_font, relief=("flat" if state == "disabled" else "raised"),
                bd=1, cursor=("arrow" if state == "disabled" else "hand2"),
                bg=("#f4f4f4" if state == "disabled" else "#e6e6e6"),
                fg=("#888888" if state == "disabled" else "#000000"),
                disabledforeground="#888888",
                activebackground="#d6d6d6", activeforeground="#000000",
                width=13, pady=3,
            )
            b.grid(row=row, column=col, sticky="ew", padx=2, pady=2)
            return b

        self.tree_add_ws_btn = _mk_tree_btn("+ Workspace", lambda: self.select_node("workspace"), 0, 0)
        self.tree_add_svc_btn = _mk_tree_btn("+ Service", self._attach_service_to_active, 0, 1)
        self.tree_add_fld_btn = _mk_tree_btn("+ Folder", self._attach_folder_to_active, 0, 2)
        self.tree_add_task_btn = _mk_tree_btn("+ Task", lambda: self._add_task_to_selected("Task"), 0, 3)
        self.tree_add_enh_btn = _mk_tree_btn("+ Error / Enh", lambda: self._add_task_to_selected("Error Report"), 1, 0)
        self.tree_remove_btn = _mk_tree_btn("Remove", self._remove_selected_child, 1, 1, state="disabled")
        self.tree_closed_btn = _mk_tree_btn("Show Closed", self._toggle_show_closed, 1, 2, state="disabled")
        self.tree_hidden_btn = _mk_tree_btn("Show Removed", self._toggle_show_hidden, 1, 3, state="disabled")
        self.tree_perm_del_btn = _mk_tree_btn("Delete Forever", self._permanently_delete_selected_hidden, 2, 0, state="disabled")
        self.tree_perm_del_btn.grid_remove()  # Visible ONLY when Removed/Hidden items are displayed
        self.tree_toolbar_btns: list[tk.Button] = [
            self.tree_add_ws_btn, self.tree_add_svc_btn, self.tree_add_fld_btn, self.tree_add_task_btn,
            self.tree_add_enh_btn, self.tree_remove_btn, self.tree_closed_btn, self.tree_hidden_btn,
            self.tree_perm_del_btn,
        ]

        tree_wrap = tk.Frame(left, bg="#ffffff", bd=1, relief="sunken")
        tree_wrap.pack(fill="both", expand=True)
        self.hierarchy_tree = ttk.Treeview(
            tree_wrap, columns=("status",), show="tree headings",
            selectmode="browse", style="ProjectSetup.Treeview",
        )
        self.hierarchy_tree.heading("#0", text="Project Hierarchy", anchor="w")
        self.hierarchy_tree.heading("status", text="Status", anchor="center")
        self.hierarchy_tree.column("#0", width=265, minwidth=180, stretch=True)
        self.hierarchy_tree.column("status", width=112, minwidth=80, anchor="center", stretch=False)
        self.hierarchy_tree.tag_configure("branch_proj", font=("Segoe UI", 9, "bold"), foreground="#111827", background="#f3f4f6")
        self.hierarchy_tree.tag_configure("branch_ws", font=("Segoe UI", 9, "bold"), foreground="#1f2937", background="#ffffff")
        self.hierarchy_tree.tag_configure("branch_task", font=("Segoe UI", 9, "bold"), foreground="#1f2937", background="#ffffff")
        self.hierarchy_tree.tag_configure("verified", foreground=BRAG_HEX["green"])
        self.hierarchy_tree.tag_configure("pending", foreground=BRAG_HEX["amber"])
        self.hierarchy_tree.tag_configure("item_error", foreground="#b91c1c")
        self.hierarchy_tree.tag_configure("item_enh", foreground="#1d4ed8")
        self.hierarchy_tree.tag_configure("item_closed", foreground="#1e7a46")
        self.hierarchy_tree.tag_configure("locked", foreground=PANE_DIS_FG, background="#eeeeee")
        self.hierarchy_tree.tag_configure("child", font=("Segoe UI", 9), foreground="#374151", background="#ffffff")
        self.hierarchy_tree.tag_configure("hidden_item", font=("Segoe UI", 9, "italic"), foreground="#7a828c", background="#f4f4f4")
        t_sb = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.hierarchy_tree.yview)
        t_sb_x = ttk.Scrollbar(tree_wrap, orient="horizontal", command=self.hierarchy_tree.xview)
        self.hierarchy_tree.configure(yscrollcommand=t_sb.set, xscrollcommand=t_sb_x.set)
        self.hierarchy_tree.grid(row=0, column=0, sticky="nsew")
        t_sb.grid(row=0, column=1, sticky="ns")
        t_sb_x.grid(row=1, column=0, sticky="ew")
        tree_wrap.rowconfigure(0, weight=1)
        tree_wrap.columnconfigure(0, weight=1)
        self.hierarchy_tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.hierarchy_tree.bind("<Double-1>", self._on_tree_double_click)

        # RIGHT PANE: Full-height single Details workspace (Errors & Enhancements merged cleanly into Tasks form)
        detail_wrap = ttk.Frame(self._paned)
        self._right_paned = detail_wrap
        cv = tk.Canvas(detail_wrap, bg=UI_BG, highlightthickness=0)
        sby = ttk.Scrollbar(detail_wrap, orient="vertical", command=cv.yview)
        self._detail_host = tk.Frame(cv, bg=UI_BG)
        wid = cv.create_window((0, 0), window=self._detail_host, anchor="nw")
        cv.configure(yscrollcommand=sby.set)
        cv.pack(side="left", fill="both", expand=True)
        sby.pack(side="right", fill="y")

        last_dims: list[tuple[int, int]] = [(0, 0)]

        def _sync_detail_canvas(_e=None) -> None:
            try:
                cw = max(100, int(cv.winfo_width()))
                ch = max(100, int(cv.winfo_height()))
                req_h = int(self._detail_host.winfo_reqheight())
                target = (cw, max(ch, req_h))
                if target == last_dims[0]:
                    return
                last_dims[0] = target
                cv.itemconfigure(wid, width=target[0], height=target[1])
                cv.configure(scrollregion=(0, 0, target[0], target[1]))
            except tk.TclError:
                pass

        self._detail_host.bind("<Configure>", _sync_detail_canvas)
        cv.bind("<Configure>", _sync_detail_canvas)
        self._detail_canvas = cv

        def _on_detail_wheel(ev) -> None:
            try:
                if cv.winfo_exists() and int(self._detail_host.winfo_reqheight()) > int(cv.winfo_height()):
                    cv.yview_scroll(int(-1 * (ev.delta / 120)), "units")
            except tk.TclError:
                pass

        cv.bind("<Enter>", lambda _e: cv.bind_all("<MouseWheel>", _on_detail_wheel))
        cv.bind("<Leave>", lambda _e: cv.unbind_all("<MouseWheel>"))

        self._paned.add(left, minsize=self._left_pane_min_w, stretch="never")
        self._paned.add(detail_wrap, minsize=self._spx(480), stretch="always")

        self._badge_lbls: dict[str, tk.Label] = {}
        self._build_llm_card(self._detail_host)
        self._build_workspace_card(self._detail_host)
        self._build_project_card(self._detail_host)
        self._build_task_card(self._detail_host)
        self._detail_cards: dict[str, tk.Widget] = {
            "llm": self._llm_card, "workspace": self._ws_card,
            "project": self._proj_card, "task": self._task_card,
        }
        for card in self._detail_cards.values():
            card.pack_forget()

        for v in (self.pv, self.uv, self.mv, self.kv):
            v.trace_add("write", lambda *_a: self._mark_dirty("llm"))
        for v in (self.wn_v, self.wh_v, self.wo_v, self.wp_v, self.wpt_v, self.wu_v, self.wf_v):
            v.trace_add("write", lambda *_a: self._mark_dirty("workspace"))
        for v in (self.pn_v, self.pt_v, self.pd_v, self.pf_extra_v, self.pg_url_v, self.pg_dir_v):
            v.trace_add("write", lambda *_a: self._mark_dirty("project"))
        for v in (self.tt_v, self.tf_v, self.t_type_v, self.t_prio_v, self.t_status_v, self.t_area_v, self.t_elem_v):
            v.trace_add("write", lambda *_a: self._mark_dirty("task"))

    # --- Left-Pane Hierarchy Tree & Context-Aware Child Attachment ---
    def _node_status_tag(self, key: str) -> tuple[str, str]:
        llm_ok = bool(self.verified.get("llm"))
        ws_ok = llm_ok and bool(self.verified.get("workspace"))
        proj_ok = ws_ok and bool(self.verified.get("project"))
        if key == "llm":
            return ("Verified", "verified") if llm_ok else ("Pending", "pending")
        if key == "workspace":
            if not llm_ok:
                return ("Locked", "locked")
            return ("Verified", "verified") if ws_ok else ("Pending", "pending")
        if key == "project":
            if not ws_ok:
                return ("Locked", "locked")
            return ("Verified", "verified") if proj_ok else ("Pending", "pending")
        if key == "task":
            if not proj_ok:
                return ("Locked", "locked")
            return ("Verified", "verified") if self.verified.get("task") else ("Pending", "pending")
        return ("", "child")

    def _set_tree_btn(self, btn: tk.Button, *, text: str | None = None, state: str = "normal") -> None:
        if text is not None:
            btn.configure(text=text)
        if state == "disabled":
            btn.configure(state="disabled", bg="#f4f4f4", fg="#888888", relief="flat", cursor="arrow")
        else:
            btn.configure(state="normal", bg="#e6e6e6", fg="#000000", relief="raised", cursor="hand2")

    def _find_hidden_record(self, kind: str, **match: Any) -> tuple[int | None, dict[str, Any] | None]:
        for idx, rec in enumerate(self._hidden_items):
            if rec.get("kind") != kind:
                continue
            if all(rec.get(k) == v for k, v in match.items()):
                return idx, rec
        return None, None

    def _insert_hidden_leaves(self, parent_iid: str, kind_filter: str | None = None) -> None:
        if not self._show_hidden or not self.hierarchy_tree.exists(parent_iid):
            return
        ic = self._tree_icons.get("hidden")
        ico = {"image": ic} if ic is not None else {}
        for hidx, hrec in enumerate(self._hidden_items):
            if str(hrec.get("status") or "").strip().lower() == "deleted":
                continue
            hk = str(hrec.get("kind") or "")
            if hk not in ("service", "folder"):
                continue
            if kind_filter and hk != kind_filter:
                continue
            if str(hrec.get("parent") or "project") != parent_iid:
                continue
            hid = f"hidden_{hidx}"
            hlbl = str(hrec.get("label") or hrec.get("path") or hk.title())
            self.hierarchy_tree.insert(
                parent_iid, "end", iid=hid,
                text=f" {hk.title()}: {hlbl}  [Removed]",
                values=("Removed",), tags=("hidden_item",), **ico,
            )
            self._node_meta[hid] = {
                "kind": hk, "parent": parent_iid, "hidden": True, "hidden_index": hidx,
                "record": hrec, "card": str(hrec.get("card") or parent_iid), "label": hlbl,
            }

    @staticmethod
    def _work_item_prefix(item_type: str) -> tuple[str, str]:
        it = str(item_type or "Task").strip()
        if it == "Issue":
            return "Issue", "error"
        if it == "Error Report":
            return "Error", "error"
        if it == "Enhancement Request":
            return "Enhancement", "enhancement"
        return "Task", "task"

    def _insert_one_task_node(self, tree_parent: str, logical_parent: str, t_rec: dict[str, Any], _ico) -> None:
        tid = str(t_rec["uid"])
        is_hid = bool(t_rec.get("hidden"))
        item_type = str(t_rec.get("item_type") or "Task").strip() or "Task"
        prefix, ico_key = self._work_item_prefix(item_type)
        raw_title = str(t_rec.get("title") or "").strip()
        p_dt, clean_title = bk.split_task_date_prefix(raw_title)
        t_title = clean_title or f"(New {prefix})"
        c_date = str(t_rec.get("created_date") or t_rec.get("created_at") or p_dt or "").strip()[:10]
        disp_title = f"{c_date} - {t_title}" if c_date else t_title
        prio = str(t_rec.get("priority") or "Medium").strip()
        status = str(t_rec.get("status") or "").strip()
        if status.lower() == "deleted":
            return
        if status == "Blocked":
            status = "Failed"
        sched_type = str(t_rec.get("schedule_type") or "one_off").strip().lower()
        sched_cad = str(t_rec.get("schedule_cadence") or "").strip()
        if is_hid:
            hidx, hrec = self._find_hidden_record("task", task_uid=tid)
            self.hierarchy_tree.insert(
                tree_parent, "end", iid=tid,
                text=f" {prefix}: {disp_title}  [Removed]",
                values=("Removed",), tags=("branch_task", "hidden_item"), open=True, **_ico("hidden"),
            )
            self._node_meta[tid] = {
                "kind": "task", "item_type": item_type, "parent": logical_parent, "task_uid": tid,
                "db_id": t_rec.get("db_id"), "enh_id": t_rec.get("enh_id"),
                "hidden": True, "hidden_index": hidx,
                "record": hrec or {"kind": "task", "task_uid": tid, "db_id": t_rec.get("db_id"), "enh_id": t_rec.get("enh_id"), "label": t_title},
                "label": t_title, "card": "task",
            }
        else:
            st_t, tg_t = self._node_status_tag("task")
            if sched_type == "scheduled":
                col_st = f"{sched_cad or 'Scheduled'} · {status or 'Scheduled'}"
                tag_st = "item_closed" if status in ("Closed", "Completed") else ("item_error" if status == "Failed" else tg_t)
            elif item_type in ("Issue", "Error Report"):
                col_st = f"{prio} · {status or 'Open'}"
                tag_st = "item_closed" if status in ("Closed", "Completed") else "item_error"
            elif item_type == "Enhancement Request":
                col_st = f"{prio} · {status or 'Open'}"
                tag_st = "item_closed" if status in ("Closed", "Completed") else ("item_error" if status == "Failed" else "item_enh")
            else:
                col_st = status if status and status != "Not Started" else st_t
                tag_st = "item_closed" if status in ("Closed", "Completed") else ("item_error" if status == "Failed" else tg_t)
            self.hierarchy_tree.insert(
                tree_parent, "end", iid=tid,
                text=f" {prefix}: {disp_title}",
                values=(col_st,), tags=("branch_task", tag_st), open=True, **_ico(ico_key),
            )
            self._node_meta[tid] = {
                "kind": "task", "item_type": item_type, "parent": logical_parent, "task_uid": tid,
                "schedule_type": sched_type,
                "db_id": t_rec.get("db_id"), "enh_id": t_rec.get("enh_id"),
                "label": t_title, "card": "task",
            }
        for fidx, fld in enumerate(t_rec.get("folders") or []):
            fid = f"{tid}_fld_{fidx}"
            fname = Path(fld).name or fld
            self.hierarchy_tree.insert(tid, "end", iid=fid, text=f" Folder: {fname}", values=("Folder",), tags=("child",), **_ico("folder"))
            self._node_meta[fid] = {"kind": "folder", "parent": tid, "index": fidx, "path": fld, "label": fname, "card": "task"}
        self._insert_hidden_leaves(tid)
        self._insert_tasks_under(tid, _ico)

    def _insert_tasks_under(self, parent_iid: str, _ico) -> None:
        """Render One-Off tasks directly under parent_iid and group Scheduled tasks under a separate Scheduled Tasks sub-group."""
        matching = [
            t_rec for t_rec in list(self._tasks)
            if str(t_rec.get("parent_iid") or "project") == parent_iid
            and str(t_rec.get("status") or "").strip().lower() != "deleted"
            and ((not bool(t_rec.get("hidden"))) or self._show_hidden)
            and (
                bool(t_rec.get("hidden"))
                or self._show_closed
                or str(t_rec.get("status") or "").strip() not in ("Closed", "Completed")
            )
        ]
        one_off = [t for t in matching if str(t.get("schedule_type") or "one_off").strip().lower() != "scheduled"]
        scheduled = [t for t in matching if str(t.get("schedule_type") or "one_off").strip().lower() == "scheduled"]
        for t_rec in one_off:
            self._insert_one_task_node(parent_iid, parent_iid, t_rec, _ico)
        if scheduled:
            grp_iid = "scheduled_tasks" if parent_iid == "project" else f"{parent_iid}_scheduled"
            self.hierarchy_tree.insert(
                parent_iid, "end", iid=grp_iid,
                text=f" Scheduled Tasks ({len(scheduled)})",
                values=("Scheduled",), tags=("branch_task",), open=True, **_ico("task"),
            )
            self._node_meta[grp_iid] = {
                "kind": "scheduled_group", "parent": parent_iid,
                "label": "Scheduled Tasks", "card": ("project" if parent_iid == "project" else "workspace"),
            }
            for t_rec in scheduled:
                self._insert_one_task_node(grp_iid, parent_iid, t_rec, _ico)

    def refresh_hierarchy_tree(self, *, select_id: str | None = None) -> None:
        if not hasattr(self, "hierarchy_tree") or not self.hierarchy_tree.winfo_exists():
            return
        cur_sel = select_id or self._selected_node_id or self._default_initial_node()
        prev_sup = self._suppress_tree_select
        self._suppress_tree_select = True
        try:
            self._populate_hierarchy_tree_nodes()
        finally:
            self._suppress_tree_select = prev_sup

        self._update_hidden_btn_caption()
        fallback = "project" if self.hierarchy_tree.exists("project") else (
            next(iter(self.hierarchy_tree.get_children()), "llm")
        )
        self.select_node(
            cur_sel if (cur_sel == "llm" or self.hierarchy_tree.exists(cur_sel)) else fallback,
            load_form=False,
        )
        self._apply_key_field_locks()

    def _populate_hierarchy_tree_nodes(self) -> None:
        self.hierarchy_tree.delete(*self.hierarchy_tree.get_children())
        self._node_meta.clear()

        def _fmt_status(s_txt: str) -> str:
            return {"Verified": "Verified", "Pending": "Pending", "Locked": "Locked"}.get(s_txt, s_txt)

        def _ico(name: str) -> dict[str, Any]:
            ic = self._tree_icons.get(name)
            return {"image": ic} if ic is not None else {}

        proj_hidden = "project" in self._hidden_branches
        if (not proj_hidden) or self._show_hidden:
            pr_name = self.pn_v.get().strip() or "(New Project)"
            pr_lbl = f" Project: {pr_name}  [{self.pt_v.get().strip() or 'IT Services'}]"
            if proj_hidden:
                hidx, hrec = self._find_hidden_record("project")
                self.hierarchy_tree.insert("", "end", iid="project", text=f"{pr_lbl}  [Hidden]", values=("Hidden",), tags=("branch_proj", "hidden_item"), open=True, **_ico("hidden"))
                self._node_meta["project"] = {"kind": "project", "card": "project", "label": pr_name, "hidden": True, "hidden_index": hidx, "record": hrec or {"kind": "project", "label": pr_name}}
            else:
                st_p, tg_p = self._node_status_tag("project")
                self.hierarchy_tree.insert("", "end", iid="project", text=pr_lbl, values=(_fmt_status(st_p),), tags=("branch_proj", tg_p), open=True, **_ico("project"))
                self._node_meta["project"] = {"kind": "project", "card": "project", "label": pr_name}

            for idx, sp in enumerate(self._subprojects):
                sp_id = f"subproj_{sp.get('id') or idx}"
                sp_lbl = f" Sub-Project: {sp.get('title') or 'Sub-Project'}  [{sp.get('platform') or 'Project'}]"
                self.hierarchy_tree.insert("project", "end", iid=sp_id, text=sp_lbl, values=("Sub-Project",), tags=("branch_proj",), **_ico("project"))
                self._node_meta[sp_id] = {"kind": "subproject", "parent": "project", "card": "project", "folder_path": str(sp.get("folder_path") or ""), "label": str(sp.get("title") or "")}

            for idx, fld in enumerate(self._split_folders(self.pf_extra_v.get())):
                fid = f"pfld_{idx}"
                fname = Path(fld).name or fld
                self.hierarchy_tree.insert("project", "end", iid=fid, text=f" Folder: {fname}", values=("Folder",), tags=("child",), **_ico("folder"))
                self._node_meta[fid] = {"kind": "folder", "parent": "project", "index": idx, "path": fld, "label": fname, "card": "project"}
            self._insert_hidden_leaves("project", "folder")

            ws_hidden = "workspace" in self._hidden_branches
            if (not ws_hidden) or self._show_hidden:
                ws_name = self.wn_v.get().strip() or "localhost"
                ws_lbl = f" Workspace: {ws_name} ({self.wo_v.get().strip() or 'OS'})"
                if ws_hidden:
                    hidx, hrec = self._find_hidden_record("workspace")
                    self.hierarchy_tree.insert("project", "end", iid="workspace", text=f"{ws_lbl}  [Hidden]", values=("Hidden",), tags=("branch_ws", "hidden_item"), open=True, **_ico("hidden"))
                    self._node_meta["workspace"] = {"kind": "workspace", "parent": "project", "label": ws_name, "card": "workspace", "hidden": True, "hidden_index": hidx, "record": hrec or {"kind": "workspace", "label": ws_name}}
                else:
                    st_w, tg_w = self._node_status_tag("workspace")
                    self.hierarchy_tree.insert("project", "end", iid="workspace", text=ws_lbl, values=(_fmt_status(st_w),), tags=("branch_ws", tg_w), open=True, **_ico("workspace"))
                    self._node_meta["workspace"] = {"kind": "workspace", "parent": "project", "label": ws_name, "card": "workspace"}

                for idx, conn in enumerate(self._connections):
                    cid = f"conn_{idx}"
                    cname = hpb.format_connection_entry(conn)
                    self.hierarchy_tree.insert("workspace", "end", iid=cid, text=f" Connection: {cname}", values=("Connection",), tags=("child",), **_ico("workspace"))
                    self._node_meta[cid] = {"kind": "connection", "parent": "workspace", "index": idx, "connection": dict(conn), "label": cname, "card": "workspace"}
                self._insert_hidden_leaves("workspace", "connection")

                for idx, svc in enumerate(self._services):
                    sid = f"svc_{idx}"
                    sname = hpb.format_service_entry(svc)
                    self.hierarchy_tree.insert("workspace", "end", iid=sid, text=f" Service: {sname}", values=("Service",), tags=("child",), **_ico("service"))
                    self._node_meta[sid] = {"kind": "service", "parent": "workspace", "index": idx, "service": dict(svc), "label": sname, "card": "workspace"}
                self._insert_hidden_leaves("workspace", "service")

                for idx, fld in enumerate(self._split_folders(self.wf_v.get())):
                    fid = f"wsfld_{idx}"
                    fname = Path(fld).name or fld
                    self.hierarchy_tree.insert("workspace", "end", iid=fid, text=f" Folder: {fname}", values=("Folder",), tags=("child",), **_ico("folder"))
                    self._node_meta[fid] = {"kind": "folder", "parent": "workspace", "index": idx, "path": fld, "label": fname, "card": "workspace"}
                self._insert_hidden_leaves("workspace", "folder")
                self._insert_tasks_under("workspace", _ico)

            if not self._tasks:
                tk_hidden = "task" in self._hidden_branches
                if (not tk_hidden) or self._show_hidden:
                    tk_name = self.tt_v.get().strip() or "(New Task)"
                    if tk_hidden:
                        hidx, hrec = self._find_hidden_record("task")
                        self.hierarchy_tree.insert("project", "end", iid="task", text=f" Task: {tk_name}  [Hidden]", values=("Hidden",), tags=("branch_task", "hidden_item"), open=True, **_ico("hidden"))
                        self._node_meta["task"] = {"kind": "task", "parent": "project", "label": tk_name, "card": "task", "hidden": True, "hidden_index": hidx, "record": hrec or {"kind": "task", "label": tk_name}}
                    else:
                        st_t, tg_t = self._node_status_tag("task")
                        self.hierarchy_tree.insert("project", "end", iid="task", text=f" Task: {tk_name}", values=(_fmt_status(st_t),), tags=("branch_task", tg_t), open=True, **_ico("task"))
                        self._node_meta["task"] = {"kind": "task", "parent": "project", "label": tk_name, "card": "task"}
                    for idx, fld in enumerate(self._split_folders(self.tf_v.get())):
                        fid = f"tfld_{idx}"
                        fname = Path(fld).name or fld
                        self.hierarchy_tree.insert("task", "end", iid=fid, text=f" Folder: {fname}", values=("Folder",), tags=("child",), **_ico("folder"))
                        self._node_meta[fid] = {"kind": "folder", "parent": "task", "index": idx, "path": fld, "label": fname, "card": "task"}
                    self._insert_hidden_leaves("task", "folder")
            else:
                self._insert_tasks_under("project", _ico)

    def _sync_task_ui_elements_for_area(self) -> None:
        if not hasattr(self, "task_elem_cb"):
            return
        area = self.t_area_v.get().strip()
        elems = tuple(sorted(bk.ENHANCEMENT_AREA_ELEMENTS.get(area, ("General",)), key=lambda s: s.lower())) if area else ("",)
        self.task_elem_cb.configure(values=elems)
        if area:
            if not self.t_elem_v.get().strip() or self.t_elem_v.get().strip() not in elems:
                self.t_elem_v.set(elems[0])
        elif self.t_elem_v.get().strip():
            self.t_elem_v.set("")

    def _sync_task_schedule_row(self, *, auto_status: bool = False) -> None:
        """Show Cadence/Time inputs only when Task Mode is 'Scheduled' (keeps One-Off tasks simple)."""
        if not hasattr(self, "_task_sched_opts") or not self._task_sched_opts.winfo_exists():
            return
        is_sched = self.t_sched_type_v.get().strip().lower() == "scheduled"
        try:
            if is_sched:
                if not self._task_sched_opts.winfo_manager():
                    self._task_sched_opts.pack(side="left", fill="x")
                if not self.t_sched_cad_v.get().strip():
                    self.t_sched_cad_v.set("Daily")
                if auto_status and self.t_status_v.get().strip() in ("", "Open"):
                    self.t_status_v.set("Scheduled")
            else:
                if self._task_sched_opts.winfo_manager():
                    self._task_sched_opts.pack_forget()
                if auto_status and self.t_status_v.get().strip() == "Scheduled":
                    self.t_status_v.set("Open")
        except tk.TclError:
            pass
        if auto_status and not self._loading:
            self._mark_dirty("task")

    def _sync_task_card_header(self) -> None:
        if not hasattr(self, "_task_card") or not self._task_card.winfo_exists():
            return
        it = self.t_type_v.get().strip() or "Task"
        cap_map = {
            "Task": "Task Details",
            "Issue": "Issue Details",
            "Error Report": "Error Details",
            "Enhancement Request": "Enhancement Details",
        }
        try:
            self._task_card.configure(text=cap_map.get(it, "Task Details"))
        except tk.TclError:
            pass
        if hasattr(self, "task_close_reopen_btn") and self.task_close_reopen_btn.winfo_exists():
            is_closed = self.t_status_v.get().strip() in ("Closed", "Completed")
            self.task_close_reopen_btn.configure(text=("Reopen" if is_closed else "Mark Closed"))
        if hasattr(self, "send_to_cline_btn") and self.send_to_cline_btn.winfo_exists():
            is_issue = it in ("Issue", "Error Report")
            self.send_to_cline_btn.configure(text=("Diagnose & Repair" if is_issue else "Send to Cline"))
        # Context-driven visibility: show Application Area / UI Element ONLY on Issue/Error/Enhancement; Task Mode ONLY on Task
        is_ui_item = it in ("Issue", "Error Report", "Enhancement Request")
        try:
            if hasattr(self, "task_area_cb") and self.task_area_cb.winfo_exists():
                if is_ui_item:
                    self.task_area_lbl.grid(row=3, column=0, sticky="w", pady=4)
                    self.task_area_cb.grid(row=3, column=1, sticky="ew", padx=(8, 12), pady=4)
                    self.task_elem_lbl.grid(row=3, column=2, sticky="w", pady=4)
                    self.task_elem_cb.grid(row=3, column=3, sticky="ew", padx=(6, 0), pady=4)
                else:
                    self.task_area_lbl.grid_remove()
                    self.task_area_cb.grid_remove()
                    self.task_elem_lbl.grid_remove()
                    self.task_elem_cb.grid_remove()
            if hasattr(self, "_task_sched_row") and self._task_sched_row.winfo_exists():
                if is_ui_item:
                    self.task_sched_lbl.grid_remove()
                    self._task_sched_row.grid_remove()
                else:
                    self.task_sched_lbl.grid(row=5, column=0, sticky="w", pady=4)
                    self._task_sched_row.grid(row=5, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=4)
            if hasattr(self, "task_desc_lbl") and self.task_desc_lbl.winfo_exists():
                if it in ("Issue", "Error Report"):
                    self.task_desc_lbl.configure(text="Error Details / Steps:")
                    self.task_check_test_lbl.configure(text="Expected / Verification:")
                elif it == "Enhancement Request":
                    self.task_desc_lbl.configure(text="Enhancement Goal:")
                    self.task_check_test_lbl.configure(text="Acceptance Criteria:")
                else:
                    self.task_desc_lbl.configure(text="Details / Description:")
                    self.task_check_test_lbl.configure(text="How to Check / Test:")
            if hasattr(self, "task_cap_selector") and self.task_cap_selector.winfo_exists() and not self._loading:
                self._refresh_task_cap_selector()
        except tk.TclError:
            pass

    def _refresh_task_cap_selector(self, *, saved_skills: list[str] | None = None, saved_tools: list[str] | None = None) -> None:
        """Refresh the interactive per-task Skills & Tools verification widget for the active Project Type & Task Type."""
        if not hasattr(self, "task_cap_selector") or not self.task_cap_selector.winfo_exists():
            return
        pt = self.pt_v.get().strip() or "IT Services"
        it = self.t_type_v.get().strip() or "Task"
        act = str((self._active_task_tpl or {}).get("activity") or "")
        ws_list = [{"host": self.wh_v.get().strip(), "os_type": self.wo_v.get().strip(), "target_type": "computer"}]
        self.task_cap_selector.refresh_context(
            pt, it,
            extra_platforms=list(getattr(self._app, "_extra_platforms", []) or []),
            targets=ws_list,
            activity=act,
            saved_skills=saved_skills,
            saved_tools=saved_tools,
        )

    def _load_task_record_into_form(self, t_rec: dict[str, Any]) -> None:
        prev_l = self._loading
        self._loading = True
        try:
            self._active_task_uid = str(t_rec.get("uid") or "")
            _pd, _ct = bk.split_task_date_prefix(str(t_rec.get("title") or ""))
            self.tt_v.set(_ct)
            it = str(t_rec.get("item_type") or "Task").strip()
            self.t_type_v.set(it if it in WORK_ITEM_TYPES else "Task")
            pr = str(t_rec.get("priority") or "Medium").strip()
            self.t_prio_v.set(pr if pr in WORK_ITEM_PRIORITIES else "Medium")
            st = str(t_rec.get("status") or "Open").strip()
            if st == "Not Started":
                st = "Open"
            elif st == "Blocked":
                st = "Failed"
            self.t_status_v.set(st if st in WORK_ITEM_STATUSES else "Open")
            st_mode = "Scheduled" if str(t_rec.get("schedule_type") or "").strip().lower() == "scheduled" else "One-Off"
            self.t_sched_type_v.set(st_mode)
            cad_val = str(t_rec.get("schedule_cadence") or "Daily").strip()
            self.t_sched_cad_v.set(cad_val if cad_val in TASK_SCHEDULE_CADENCES else "Daily")
            self.t_sched_time_v.set(str(t_rec.get("schedule_time") or "").strip())
            self._sync_task_schedule_row(auto_status=False)
            area = str(t_rec.get("app_area") or "").strip()
            self.t_area_v.set(area)
            self._sync_task_ui_elements_for_area()
            self.t_elem_v.set(str(t_rec.get("ui_element") or "").strip())
            c_dt = str(t_rec.get("created_date") or t_rec.get("created_at") or "").strip()[:16] or "(auto)"
            cl_dt = str(t_rec.get("actual_date") or t_rec.get("closed_at") or "").strip()[:16] or "—"
            self.t_dates_v.set(f"Created: {c_dt}  |  Closed: {cl_dt}")
            self.tf_v.set("; ".join(str(x).strip() for x in (t_rec.get("folders") or []) if str(x).strip()))
            if hasattr(self, "task_desc_txt"):
                self.task_desc_txt.delete("1.0", "end")
                desc_val = str(t_rec.get("description") or "").strip()
                if desc_val:
                    self.task_desc_txt.insert("1.0", desc_val)
            if hasattr(self, "task_notes_txt"):
                self.task_notes_txt.delete("1.0", "end")
                notes_val = str(
                    t_rec.get("check_test") or t_rec.get("how_to_check_test") or t_rec.get("comments") or t_rec.get("notes") or ""
                ).strip()
                if notes_val:
                    self.task_notes_txt.insert("1.0", notes_val)
            p_iid = str(t_rec.get("parent_iid") or "project")
            p_kind = str(t_rec.get("parent_kind") or "project")
            p_lbl = str((self._node_meta.get(p_iid) or {}).get("label") or p_kind.title())
            self._task_parent_ctx = {"kind": p_kind, "iid": p_iid, "label": p_lbl, "db_id": t_rec.get("parent_task_id")}
            if hasattr(self, "task_parent_var"):
                self.task_parent_var.set(f"Attached Parent: {p_kind.title()} '{p_lbl}'")
            self._task_saved_values = dict(t_rec.get("fields") or {})
            tpl_t = str(t_rec.get("template_title") or "").strip()
            if tpl_t and tpl_t in self._task_tpl_map:
                self.tpl_v.set(tpl_t)
                self._active_task_tpl = self._task_tpl_map[tpl_t]
            else:
                self.tpl_v.set(STANDARD_ITEM_TEMPLATE)
                self._active_task_tpl = None
            self._render_template_fields("task", self._active_task_tpl)
            self._sync_task_card_header()
            sv_sk = t_rec.get("selected_skills") if isinstance(t_rec.get("selected_skills"), list) else None
            sv_tl = t_rec.get("selected_tools") if isinstance(t_rec.get("selected_tools"), list) else None
            self._refresh_task_cap_selector(saved_skills=sv_sk, saved_tools=sv_tl)
        finally:
            self._loading = prev_l

    def select_node(self, node_id: str, *, load_form: bool = True) -> None:
        if not hasattr(self, "hierarchy_tree"):
            return
        if load_form:
            self._creating_new_task = False
        self._selected_node_id = node_id
        if node_id == "llm":
            if self.hierarchy_tree.selection():
                self._ignore_tree_select_iid = ""
                self.hierarchy_tree.selection_remove(*self.hierarchy_tree.selection())
            card_key = "llm"
        else:
            if not self.hierarchy_tree.exists(node_id):
                return
            if self.hierarchy_tree.selection() != (node_id,):
                # ttk.Treeview.selection_set queues <<TreeviewSelect>> asynchronously on idle;
                # record the programmatic target so _on_tree_select does not overwrite unsaved form edits.
                self._ignore_tree_select_iid = node_id
                self.hierarchy_tree.selection_set(node_id)
                self.hierarchy_tree.focus(node_id)
            meta = self._node_meta.get(node_id) or {"kind": "project", "card": "project"}
            card_key = "task" if self._creating_new_task else str(meta.get("card") or "project")
            if load_form and (not self._creating_new_task) and meta.get("kind") == "task" and meta.get("task_uid"):
                t_rec = next((t for t in self._tasks if t.get("uid") == meta["task_uid"]), None)
                if t_rec is not None:
                    self._load_task_record_into_form(t_rec)
        if self._visible_card_key != card_key:
            for k, card in self._detail_cards.items():
                if k != card_key and card.winfo_manager():
                    card.pack_forget()
            target_card = self._detail_cards.get(card_key)
            if target_card is not None and not target_card.winfo_manager():
                target_card.pack(fill="both", expand=True, padx=4, pady=2)
            self._visible_card_key = card_key
        self._sync_tree_toolbar()

    def _on_tree_double_click(self, _e=None) -> None:
        sel = self.hierarchy_tree.selection()
        if not sel:
            return
        meta = self._node_meta.get(sel[0]) or {}
        if meta.get("kind") == "subproject" and meta.get("folder_path") and callable(self._on_open_subproject):
            self._on_open_subproject(str(meta["folder_path"]))

    def _on_tree_select(self, _e=None) -> None:
        if self._suppress_tree_select:
            return
        sel = self.hierarchy_tree.selection()
        if not sel:
            return
        nid = sel[0]
        if self._ignore_tree_select_iid is not None and nid == self._ignore_tree_select_iid:
            self._ignore_tree_select_iid = None
            return
        self._ignore_tree_select_iid = None
        if nid == self._selected_node_id:
            meta = self._node_meta.get(nid) or {}
            if meta.get("kind") == "task" and meta.get("task_uid") == self._active_task_uid and not self._creating_new_task:
                return
        self.select_node(nid)

    def _update_closed_btn_caption(self) -> None:
        if not hasattr(self, "tree_closed_btn"):
            return
        closed_cnt = sum(
            1 for t in self._tasks
            if (not bool(t.get("hidden"))) and str(t.get("status") or "").strip() in ("Closed", "Completed")
        )
        lbl = "Hide Closed" if self._show_closed else "Show Closed"
        self._set_tree_btn(self.tree_closed_btn, text=lbl, state=("normal" if (closed_cnt > 0 or self._show_closed) else "disabled"))

    def _toggle_show_closed(self) -> None:
        self._show_closed = not self._show_closed
        self.refresh_hierarchy_tree(select_id=self._selected_node_id)

    def _update_hidden_btn_caption(self) -> None:
        if hasattr(self, "tree_hidden_btn"):
            cnt = len(self._hidden_items)
            lbl = "Hide Removed" if self._show_hidden else "Show Removed"
            self._set_tree_btn(self.tree_hidden_btn, text=lbl, state=("normal" if (cnt > 0 or self._show_hidden) else "disabled"))
        if hasattr(self, "tree_perm_del_btn"):
            if self._show_hidden:
                self.tree_perm_del_btn.grid()
            else:
                self.tree_perm_del_btn.grid_remove()
        self._update_closed_btn_caption()

    def _toggle_show_hidden(self) -> None:
        self._show_hidden = not self._show_hidden
        self.refresh_hierarchy_tree(select_id=self._selected_node_id)

    def _add_task_to_selected(self, default_item_type: str = "Task") -> None:
        """Create a new Task, Error Report, or Enhancement Request attached to the currently selected parent."""
        meta = self._node_meta.get(self._selected_node_id) or {}
        if meta.get("hidden"):
            return
        kind = str(meta.get("kind") or "project")
        default_sched_mode = "Scheduled" if kind == "scheduled_group" else "One-Off"
        if kind in ("project", "workspace", "task"):
            parent_iid = self._selected_node_id
            parent_kind = kind
            parent_lbl = str(meta.get("label") or kind.title())
            parent_db_id = meta.get("db_id")
        else:
            parent_iid = str(meta.get("parent") or "project")
            pmeta = self._node_meta.get(parent_iid) or {"kind": "project", "label": self.pn_v.get().strip() or "Project"}
            parent_kind = str(pmeta.get("kind") or "project")
            parent_lbl = str(pmeta.get("label") or parent_kind.title())
            parent_db_id = pmeta.get("db_id")

        norm_type = default_item_type if default_item_type in WORK_ITEM_TYPES else "Task"
        self._active_task_uid = None
        self._creating_new_task = True
        self._task_parent_ctx = {
            "kind": parent_kind, "iid": parent_iid, "label": parent_lbl,
            "db_id": parent_db_id if parent_kind == "task" else None,
        }
        prev_l = self._loading
        self._loading = True
        try:
            self.tt_v.set("")
            self.t_type_v.set(norm_type)
            self.t_prio_v.set("High" if norm_type in ("Issue", "Error Report") else "Medium")
            self.t_sched_type_v.set(default_sched_mode)
            self.t_sched_cad_v.set("Daily")
            self.t_sched_time_v.set("")
            self.t_status_v.set("Scheduled" if default_sched_mode == "Scheduled" else "Open")
            self._sync_task_schedule_row(auto_status=False)
            areas = tuple(bk.ENHANCEMENT_AREA_ELEMENTS.keys())
            self.t_area_v.set(areas[0] if norm_type != "Task" and areas else "")
            self._sync_task_ui_elements_for_area()
            self.t_dates_v.set("Created: (auto)  |  Closed: —")
            self.tf_v.set("")
            if hasattr(self, "task_desc_txt"):
                self.task_desc_txt.delete("1.0", "end")
            if hasattr(self, "task_notes_txt"):
                self.task_notes_txt.delete("1.0", "end")
            self._task_saved_values = {}
            self.tpl_v.set(STANDARD_ITEM_TEMPLATE)
            self._active_task_tpl = None
            self._render_template_fields("task", None)
            self._panel_errors.pop("task", None)
            self._panel_success.pop("task", None)
            if hasattr(self, "task_parent_var"):
                self.task_parent_var.set(f"Attached Parent: {parent_kind.title()} '{parent_lbl}'")
            self._sync_task_card_header()
        finally:
            self._loading = prev_l
        for k, card in self._detail_cards.items():
            card.pack_forget()
            if k == "task":
                card.pack(fill="both", expand=True, padx=4, pady=2)
        self._set_subtree_enabled(getattr(self, "_task_card", None), True)
        self._set_panel_badge("task", f"New {norm_type} under {parent_kind.title()} '{parent_lbl}' — enter Title & click Verify / Save", "amber")
        try:
            if hasattr(self, "task_title_ent"):
                self.task_title_ent.focus_set()
        except tk.TclError:
            pass

    def _sync_tree_toolbar(self) -> None:
        meta = self._node_meta.get(self._selected_node_id) or {}
        is_hidden = bool(meta.get("hidden"))
        kind = meta.get("kind", "")
        parent_scope = meta.get("parent") or kind
        has_sel = self._selected_node_id in self._node_meta

        can_svc = (not is_hidden) and (kind in ("workspace", "service") or parent_scope == "workspace")
        can_fld = (not is_hidden) and (kind in ("project", "workspace", "task", "service", "folder"))
        can_task = (not is_hidden) and (
            kind in ("project", "workspace", "task", "service", "folder", "scheduled_group") or self.hierarchy_tree.exists("project")
        )
        self._set_tree_btn(self.tree_add_ws_btn, state=("normal" if not is_hidden else "disabled"))
        self._set_tree_btn(self.tree_add_svc_btn, state=("normal" if can_svc else "disabled"))
        self._set_tree_btn(self.tree_add_fld_btn, state=("normal" if can_fld else "disabled"))
        self._set_tree_btn(self.tree_add_task_btn, state=("normal" if can_task else "disabled"))
        if hasattr(self, "tree_add_enh_btn"):
            self._set_tree_btn(self.tree_add_enh_btn, state=("normal" if can_task else "disabled"))

        if is_hidden and has_sel:
            self._set_tree_btn(self.tree_remove_btn, text="Restore", state="normal")
            self._set_tree_btn(self.tree_perm_del_btn, text="Delete Forever", state="normal")
        elif has_sel and kind in ("project", "workspace", "task", "service", "folder"):
            self._set_tree_btn(self.tree_remove_btn, text="Remove", state="normal")
            self._set_tree_btn(self.tree_perm_del_btn, text="Delete Forever", state="disabled")
        else:
            self._set_tree_btn(self.tree_remove_btn, text="Remove", state="disabled")
            self._set_tree_btn(self.tree_perm_del_btn, text="Delete Forever", state="disabled")
        self._update_hidden_btn_caption()

    def _attach_service_to_active(self) -> None:
        if not self.verified.get("llm"):
            return
        self.select_node("workspace")
        self.svc_cb.focus_set()

    def _attach_folder_to_active(self) -> None:
        meta = self._node_meta.get(self._selected_node_id) or {}
        kind = meta.get("kind") or "project"
        scope = kind if kind in ("workspace", "project", "task") else (meta.get("parent") or "project")
        if scope == "project":
            self._append_folder_to(self.pf_extra_v, "Attach Folder to Active Project", "project")
        elif scope == "task":
            self._append_folder_to(self.tf_v, "Attach Folder to Active Task", "task")
        else:
            self._append_folder_to(self.wf_v, "Attach Folder to Active Workspace", "workspace")
        self.refresh_hierarchy_tree(select_id=self._selected_node_id)

    def _remove_selected_child(self, *, confirm: bool = True) -> bool:
        """Soft-delete (hide) ANY selected branch or leaf with a confirmation warning, or restore a selected hidden item."""
        meta = self._node_meta.get(self._selected_node_id) or {}
        if not meta:
            return False
        if meta.get("hidden"):
            return self._restore_selected_hidden()
        kind = str(meta.get("kind") or "")
        if kind not in ("project", "workspace", "task", "service", "folder"):
            return False
        label = str(meta.get("label") or kind)
        is_branch = kind in ("project", "workspace", "task")
        if confirm and not getattr(self._app, "_start_hidden", False):
            branch_note = "\nAll child items under this branch will also be hidden." if is_branch else ""
            ans = messagebox.askyesno(
                "Confirm Remove",
                f"Do you really want to remove {kind.title()} '{label}'?{branch_note}\n\n"
                "Removed items are hidden (not permanently deleted) and can be recovered later via 'Show Removed'.",
                parent=self._app,
            )
            if not ans:
                return False

        now_iso = _dt.datetime.now().isoformat(timespec="seconds")
        parent = str(meta.get("parent") or "project")
        if kind in ("project", "workspace", "task"):
            task_uid = str(meta.get("task_uid") or "")
            if kind == "task" and task_uid:
                for t_item in self._tasks:
                    if t_item.get("uid") == task_uid:
                        t_item["hidden"] = True
                        break
                rec = {
                    "kind": "task", "parent": parent, "task_uid": task_uid,
                    "db_id": meta.get("db_id"), "enh_id": meta.get("enh_id"),
                    "item_type": meta.get("item_type", "Task"),
                    "label": label, "card": "task",
                    "hidden_at": now_iso, "title": label,
                }
                self._hidden_items = [x for x in self._hidden_items if x.get("task_uid") != task_uid]
                self._hidden_items.append(rec)
            else:
                self._hidden_branches.add(kind)
                rec = {
                    "kind": kind, "parent": ("" if kind == "project" else "project"),
                    "label": label, "card": kind, "hidden_at": now_iso,
                    "folder": self.pd_v.get().strip() if kind == "project" else "",
                    "host": self.wh_v.get().strip() if kind == "workspace" else "",
                    "title": self.tt_v.get().strip() if kind == "task" else "",
                }
                self._hidden_items = [x for x in self._hidden_items if not (x.get("kind") == kind and not x.get("task_uid"))]
                self._hidden_items.append(rec)
            if callable(self._on_soft_delete):
                try:
                    self._on_soft_delete(kind, rec)
                except Exception:
                    pass
            next_sel = "project" if kind != "project" and "project" not in self._hidden_branches else "llm"
            self.refresh_hierarchy_tree(select_id=next_sel)
            return True

        idx = int(meta.get("index", -1))
        if kind == "connection" and 0 <= idx < len(self._connections):
            conn_copy = dict(self._connections[idx])
            self._remove_connection(idx)
            rec = {"kind": "connection", "parent": "workspace", "label": label, "connection": conn_copy, "card": "workspace", "hidden_at": now_iso}
            self._hidden_items.append(rec)
            if callable(self._on_soft_delete):
                try:
                    self._on_soft_delete("connection", rec)
                except Exception:
                    pass
            self.refresh_hierarchy_tree(select_id="workspace")
            return True

        if kind == "service" and 0 <= idx < len(self._services):
            svc_copy = dict(self._services[idx])
            self._remove_service(idx)
            rec = {"kind": "service", "parent": "workspace", "label": label, "service": svc_copy, "card": "workspace", "hidden_at": now_iso}
            self._hidden_items.append(rec)
            if callable(self._on_soft_delete):
                try:
                    self._on_soft_delete("service", rec)
                except Exception:
                    pass
            self.refresh_hierarchy_tree(select_id="workspace")
            return True

        if kind == "folder":
            var_map = {"workspace": self.wf_v, "project": self.pf_extra_v, "task": self.tf_v}
            v = var_map.get(parent)
            if v is not None:
                cur = self._split_folders(v.get())
                if 0 <= idx < len(cur):
                    removed_path = cur.pop(idx)
                    v.set("; ".join(cur))
                    self._mark_dirty(parent)
                    rec = {"kind": "folder", "parent": parent, "label": label, "path": removed_path, "card": parent, "hidden_at": now_iso}
                    self._hidden_items.append(rec)
                    if callable(self._on_soft_delete):
                        try:
                            self._on_soft_delete("folder", rec)
                        except Exception:
                            pass
                    self.refresh_hierarchy_tree(select_id=parent)
                    return True
        return False

    def _restore_selected_hidden(self) -> bool:
        """Recover the currently selected hidden branch or leaf back into the Project Hierarchy tree."""
        meta = self._node_meta.get(self._selected_node_id) or {}
        if not meta.get("hidden"):
            return False
        hidx = meta.get("hidden_index")
        if hidx is None or not (0 <= int(hidx) < len(self._hidden_items)):
            rec = dict(meta.get("record") or {"kind": meta.get("kind"), "label": meta.get("label")})
        else:
            rec = self._hidden_items.pop(int(hidx))
        kind = str(rec.get("kind") or meta.get("kind") or "")
        parent = str(rec.get("parent") or meta.get("parent") or "project")
        task_uid = str(rec.get("task_uid") or meta.get("task_uid") or "")
        if kind == "task" and task_uid:
            for t_item in self._tasks:
                if t_item.get("uid") == task_uid:
                    t_item["hidden"] = False
                    break
            target_sel = task_uid
        elif kind in ("project", "workspace", "task"):
            self._hidden_branches.discard(kind)
            if kind != "project":
                self._hidden_branches.discard("project")
                self._hidden_items = [x for x in self._hidden_items if not (x.get("kind") == "project" and not x.get("task_uid"))]
            target_sel = kind
        elif kind == "connection":
            self._hidden_branches.discard("project")
            self._hidden_branches.discard("workspace")
            conn = rec.get("connection")
            if isinstance(conn, dict):
                self._connections.append(dict(conn))
                self._render_connections_list()
                self._mark_dirty("workspace")
            target_sel = "workspace"
        elif kind == "service":
            self._hidden_branches.discard("project")
            self._hidden_branches.discard("workspace")
            svc = rec.get("service")
            if isinstance(svc, dict):
                self._services.append(dict(svc))
                self._render_services_list()
                self._mark_dirty("workspace")
            target_sel = "workspace"
        elif kind == "folder":
            self._hidden_branches.discard("project")
            if parent in ("workspace", "task"):
                self._hidden_branches.discard(parent)
            var_map = {"workspace": self.wf_v, "project": self.pf_extra_v, "task": self.tf_v}
            v = var_map.get(parent)
            rpath = str(rec.get("path") or "").strip()
            if v is not None and rpath:
                cur = self._split_folders(v.get())
                if rpath not in cur:
                    cur.append(rpath)
                    v.set("; ".join(cur))
                    self._mark_dirty(parent)
            target_sel = parent
        else:
            target_sel = "project"
        if callable(self._on_restore_deleted):
            try:
                self._on_restore_deleted(kind, rec)
            except Exception:
                pass
        if not self._hidden_items:
            self._show_hidden = False
        self.refresh_hierarchy_tree(select_id=target_sel)
        return True

    def _permanently_delete_selected_hidden(self, *, confirm: bool = True) -> bool:
        """Permanently delete a previously removed/hidden item after explicit user confirmation."""
        meta = self._node_meta.get(self._selected_node_id) or {}
        if not meta.get("hidden"):
            return False
        kind = str(meta.get("kind") or "item")
        label = str(meta.get("label") or kind)
        if confirm and not getattr(self._app, "_start_hidden", False):
            ans = messagebox.askyesno(
                "Permanent Delete",
                f"Permanently delete removed {kind.title()} '{label}'?\n\n"
                "WARNING: This marks the record as Deleted in the database and cannot be undone.",
                icon="warning",
                parent=self._app,
            )
            if not ans:
                return False
        hidx = meta.get("hidden_index")
        if hidx is not None and 0 <= int(hidx) < len(self._hidden_items):
            rec = self._hidden_items.pop(int(hidx))
        else:
            rec = dict(meta.get("record") or {"kind": kind, "label": label, "db_id": meta.get("db_id")})
        task_uid = str(rec.get("task_uid") or meta.get("task_uid") or "")
        if kind == "task" and task_uid:
            self._tasks = [t for t in self._tasks if t.get("uid") != task_uid and t.get("parent_iid") != task_uid]
        elif kind in ("project", "workspace", "task"):
            self._hidden_branches.discard(kind)
            if kind == "task":
                prev_l = self._loading
                self._loading = True
                try:
                    self.tt_v.set("")
                    self.tf_v.set("")
                finally:
                    self._loading = prev_l
        if callable(self._on_permanent_delete):
            try:
                self._on_permanent_delete(kind, rec)
            except Exception:
                pass
        if not self._hidden_items:
            self._show_hidden = False
        next_sel = "project" if self.hierarchy_tree.exists("project") and kind != "project" else "llm"
        self.refresh_hierarchy_tree(select_id=next_sel)
        return True

    def _add_panel_footer(
        self,
        card: tk.Misc,
        key: str,
        row: int,
        verify_cmd: Callable[[], None],
        *,
        pro_label: str = "",
        pro_cmd: Callable[[], None] | None = None,
    ) -> ttk.Button:
        foot = ttk.Frame(card)
        foot.grid(row=row, column=0, columnspan=4, sticky="ew", pady=(8, 0))
        badge = tk.Label(foot, text="Not Verified", bg=UI_BG, fg=BRAG_HEX["amber"], font=("Segoe UI", 8, "bold"), anchor="w")
        badge.pack(side="left", fill="x", expand=True)
        self._badge_lbls[key] = badge
        vbtn = ttk.Button(foot, text="Verify / Save", command=verify_cmd, width=14)
        vbtn.pack(side="right")
        if pro_label and pro_cmd is not None:
            ttk.Button(foot, text=pro_label, command=pro_cmd).pack(side="right", padx=(0, 8))
        self._refresh_panel_badge(key)
        return vbtn

    def _build_llm_card(self, parent: tk.Misc) -> None:
        c1 = ttk.LabelFrame(parent, text="AI Model", padding=8)
        self._llm_card = c1
        c1.columnconfigure(1, weight=1)
        c1.columnconfigure(3, weight=1)
        ttk.Label(c1, text="Provider *:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", pady=3)
        pcb = ttk.Combobox(c1, textvariable=self.pv, values=("openai", "gemini"), state="readonly", width=16)
        pcb.grid(row=0, column=1, sticky="w", padx=(6, 12), pady=3)
        ttk.Label(c1, text="LLM Model *:", font=("Segoe UI", 9, "bold")).grid(row=0, column=2, sticky="w", pady=3)
        mrow = ttk.Frame(c1)
        mrow.grid(row=0, column=3, sticky="ew", padx=(6, 0), pady=3)
        self.llm_model_cb = ttk.Combobox(mrow, textvariable=self.mv, values=([self.mv.get()] if self.mv.get() else []), state="normal", width=24)
        self.llm_model_cb.pack(side="left", fill="x", expand=True)
        ttk.Button(mrow, text="Refresh", command=self._refresh_models_now, width=8).pack(side="left", padx=(4, 0))
        ttk.Button(mrow, text="Best Local", command=self._pick_best_local, width=10).pack(side="left", padx=(4, 0))
        ttk.Label(c1, text="Base URL:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", pady=3)
        u_ent = ttk.Entry(c1, textvariable=self.uv, width=34)
        u_ent.grid(row=1, column=1, sticky="ew", padx=(6, 12), pady=3)
        ttk.Label(c1, text="API Key:", font=("Segoe UI", 9, "bold")).grid(row=1, column=2, sticky="w", pady=3)
        k_ent = ttk.Entry(c1, textvariable=self.kv, show="*", width=28)
        k_ent.grid(row=1, column=3, sticky="ew", padx=(6, 0), pady=3)
        ttk.Label(c1, textvariable=self.mst_v, font=("Segoe UI", 8)).grid(row=2, column=0, columnspan=4, sticky="w", pady=(3, 0))
        self.verify_llm_btn = self._add_panel_footer(
            c1, "llm", 3, self._verify_save_llm,
            pro_label="Manage AI Models", pro_cmd=self._on_open_admin_llm,
        )
        pcb.bind("<<ComboboxSelected>>", self._schedule_refresh)
        self.uv.trace_add("write", self._schedule_refresh)
        self.kv.trace_add("write", self._schedule_refresh)
        u_ent.bind("<FocusOut>", self._schedule_refresh)
        k_ent.bind("<FocusOut>", self._schedule_refresh)

    def _build_workspace_card(self, parent: tk.Misc) -> None:
        col0_w = self._spx(136)
        col2_w = self._spx(116)
        ws_caps = ["This PC", "Add Connection", "Add Service", "Add Folder", "Check / Test", "Verify / Save"]
        if self._on_open_admin_workspaces is not None:
            ws_caps.append("Manage Workspaces")
        w_bw, w_bh = self._measure_uniform_btn_size(ws_caps, min_w=116, min_h=30)
        c2 = ttk.LabelFrame(parent, text="Workspace Details", padding=(16, 14))
        self._ws_card = c2
        c2.columnconfigure(0, minsize=col0_w)
        c2.columnconfigure(1, weight=2)
        c2.columnconfigure(2, minsize=col2_w)
        c2.columnconfigure(3, weight=3)
        c2.rowconfigure(5, weight=1)

        self._ws_lock_bar, self._ws_lock_lbl, self.ws_unlock_btn = self._build_lock_banner(c2, "workspace")
        self._ws_lock_bar.grid(row=0, column=0, columnspan=4, sticky="ew", pady=(0, 8))
        self._ws_lock_bar.grid_remove()

        self._mk_wrapped_caption(c2, "Workspace Name *:").grid(row=1, column=0, sticky="w", pady=7)
        self.ws_name_ent = ttk.Entry(c2, textvariable=self.wn_v, width=22)
        self.ws_name_ent.grid(row=1, column=1, sticky="ew", padx=(8, 18), pady=7)
        self._mk_wrapped_caption(c2, "Host / IP *:", wrap=self._spx(110)).grid(row=1, column=2, sticky="w", pady=7)
        self.ws_host_ent = ttk.Entry(c2, textvariable=self.wh_v, width=22)
        self.ws_host_ent.grid(row=1, column=3, sticky="ew", padx=(8, 0), pady=7)
        self.ws_host_ent.bind("<FocusOut>", lambda _e: self._on_workspace_host_change())
        self.wh_v.trace_add("write", lambda *_a: self._on_workspace_host_change())

        self._mk_wrapped_caption(c2, "Workspace OS *:").grid(row=2, column=0, sticky="w", pady=7)
        self.ws_os_cb = ttk.Combobox(
            c2, textvariable=self.wo_v,
            values=("Linux", "macOS", "Network Device", "Printer / Peripheral", "Router / Switch / Firewall", "Windows 10", "Windows 11", "Windows Server"),
            state="readonly", width=22,
        )
        self.ws_os_cb.grid(row=2, column=1, sticky="ew", padx=(8, 18), pady=7)
        self.ws_os_cb.bind("<<ComboboxSelected>>", self._on_workspace_os_change)
        self._mk_wrapped_caption(c2, "Protocol / Port:", wrap=self._spx(110)).grid(row=2, column=2, sticky="w", pady=7)
        pr_f = ttk.Frame(c2)
        pr_f.grid(row=2, column=3, sticky="ew", padx=(8, 0), pady=7)
        w_this_pc, self.ws_this_pc_btn = self._make_fixed_action_btn(pr_f, "This PC", self._set_this_pc, px_w=w_bw, px_h=w_bh)
        w_this_pc.pack(side="right", padx=(8, 0))
        self.ws_proto_cb = ttk.Combobox(pr_f, textvariable=self.wp_v, values=("http", "https", "local", "rdp", "ssh-dpapi", "vnc", "winrm", "winrm-https"), state="readonly", width=10)
        self.ws_proto_cb.pack(side="left", fill="x", expand=True)
        self.ws_proto_cb.bind("<<ComboboxSelected>>", self._on_workspace_protocol_change)
        self.ws_port_ent = ttk.Entry(pr_f, textvariable=self.wpt_v, width=7)
        self.ws_port_ent.pack(side="left", padx=(6, 0))

        self._mk_wrapped_caption(c2, "Site / App URL:").grid(row=3, column=0, sticky="w", pady=7)
        self.ws_url_ent = ttk.Entry(c2, textvariable=self.wu_v, width=26)
        self.ws_url_ent.grid(row=3, column=1, sticky="ew", padx=(8, 18), pady=7)
        self._mk_wrapped_caption(c2, "Login Credentials:", wrap=self._spx(110)).grid(row=3, column=2, sticky="w", pady=7)
        cred_f = ttk.Frame(c2)
        cred_f.grid(row=3, column=3, sticky="ew", padx=(8, 0), pady=7)
        self.ws_creds_btn = tk.Button(
            cred_f, text="Login Credentials...", command=self._open_workspace_credentials_dialog,
            font=("Segoe UI", 8, "bold"), relief="raised", bd=1, cursor="hand2",
            bg="#e6e6e6", fg="#000000", activebackground="#d6d6d6", padx=8, pady=2,
        )
        self.ws_creds_btn.pack(side="right", padx=(6, 0))
        self._ws_creds_lbl = tk.Label(cred_f, text="Local (Not Needed)", bg=PANE_EN_BG, fg="#555555", font=("Segoe UI", 8, "bold"), anchor="w")
        self._ws_creds_lbl.pack(side="left", fill="x", expand=True)

        # Row 4: OS-Aware Workspace Connections (SSH, RDP, WinRM, VNC, Open Interpreter — distinct from Services)
        self._mk_wrapped_caption(c2, "Connections:").grid(row=4, column=0, sticky="nw", pady=(10, 6))
        conn_col = ttk.Frame(c2)
        conn_col.grid(row=4, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=6)
        self._ws_connections_col = conn_col
        cn_top = ttk.Frame(conn_col)
        cn_top.pack(fill="x")
        self.ws_deploy_oi_btn = tk.Button(
            cn_top, text="Deploy Open Interpreter", command=self._open_deploy_oi_dialog,
            font=("Segoe UI", 8, "bold"), relief="raised", bd=1, cursor="hand2",
            bg="#dbeafe", fg="#0c2d57", activebackground="#bfdbfe", padx=8, pady=2,
        )
        self.ws_deploy_oi_btn.pack(side="right", padx=(6, 0))
        w_add_conn, self.add_conn_btn = self._make_fixed_action_btn(cn_top, "Add Connection", self._add_selected_connection, px_w=w_bw, px_h=w_bh)
        w_add_conn.pack(side="right", padx=(8, 0))
        self.conn_port_ent = ttk.Entry(cn_top, textvariable=self.conn_port_v, width=7)
        self.conn_port_ent.pack(side="right", padx=(4, 0))
        ttk.Label(cn_top, text="Port:", font=("Segoe UI", 8, "bold")).pack(side="right", padx=(8, 0))
        self.conn_cb = ttk.Combobox(cn_top, textvariable=self.conn_choice_v, state="readonly", width=26)
        self.conn_cb.pack(side="left", fill="x", expand=True)
        self.conn_cb.bind("<<ComboboxSelected>>", self._on_connection_combo_change)
        self._conn_list_frame = tk.Frame(conn_col, bg=UI_CARD_BG, bd=1, relief="sunken", padx=8, pady=4)
        self._conn_list_frame._keep_bg = True
        self._conn_list_frame.pack(fill="x", pady=(6, 0))

        self._mk_wrapped_caption(c2, "Services:").grid(row=5, column=0, sticky="nw", pady=(10, 7))
        svc_col = ttk.Frame(c2)
        svc_col.grid(row=5, column=1, columnspan=3, sticky="nsew", padx=(8, 0), pady=7)
        self._ws_services_col = svc_col
        s_top = ttk.Frame(svc_col)
        s_top.pack(fill="x")
        w_add_svc, self.add_svc_btn = self._make_fixed_action_btn(s_top, "Add Service", self._add_selected_service, px_w=w_bw, px_h=w_bh)
        w_add_svc.pack(side="right", padx=(8, 0))
        self.svc_port_ent = ttk.Entry(s_top, textvariable=self.svc_port_v, width=7)
        self.svc_port_ent.pack(side="right", padx=(4, 0))
        ttk.Label(s_top, text="Port:", font=("Segoe UI", 8, "bold")).pack(side="right", padx=(8, 0))
        self.svc_cb = ttk.Combobox(s_top, textvariable=self.svc_choice_v, state="readonly", width=28)
        self.svc_cb.pack(side="left", fill="x", expand=True)
        self.svc_cb.bind("<<ComboboxSelected>>", self._on_service_combo_change)

        self._other_svc_row = ttk.Frame(svc_col)
        ttk.Label(self._other_svc_row, text="Name / Brief Description:", font=("Segoe UI", 8, "bold")).pack(side="left")
        self.other_svc_name_ent = ttk.Entry(self._other_svc_row, textvariable=self.other_svc_name_v, width=26)
        self.other_svc_name_ent.pack(side="left", fill="x", expand=True, padx=(6, 10))
        ttk.Label(self._other_svc_row, text="Port:", font=("Segoe UI", 8, "bold")).pack(side="left")
        self.other_svc_port_ent = ttk.Entry(self._other_svc_row, textvariable=self.other_svc_port_v, width=7)
        self.other_svc_port_ent.pack(side="left", padx=(6, 0))
        self._svc_list_frame = tk.Frame(svc_col, bg=UI_CARD_BG, bd=1, relief="sunken", padx=8, pady=6)
        self._svc_list_frame._keep_bg = True
        self._svc_list_frame.pack(fill="both", expand=True, pady=(8, 0))

        self._mk_wrapped_caption(c2, "Workspace Folders:").grid(row=6, column=0, sticky="w", pady=7)
        fr_f = ttk.Frame(c2)
        fr_f.grid(row=6, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=7)
        w_ws_addf, self.ws_add_folder_btn = self._make_fixed_action_btn(
            fr_f, "Add Folder", lambda: self._append_folder_to(self.wf_v, "Add Workspace Folder", "workspace"), px_w=w_bw, px_h=w_bh,
        )
        w_ws_addf.pack(side="right", padx=(8, 0))
        self.ws_folders_ent = ttk.Entry(fr_f, textvariable=self.wf_v, width=40)
        self.ws_folders_ent.pack(side="left", fill="x", expand=True)

        self._build_deployed_capabilities_bar(c2, "workspace", row=7)

        ws_foot = ttk.Frame(c2)
        ws_foot.grid(row=8, column=0, columnspan=4, sticky="ew", pady=(10, 2))
        w_ws_save, self.verify_ws_btn = self._make_fixed_action_btn(ws_foot, "Verify / Save", self._verify_save_workspace, px_w=w_bw, px_h=w_bh, accent=True)
        w_ws_save.pack(side="right")
        w_ws_chk, self.check_ws_btn = self._make_fixed_action_btn(ws_foot, "Check / Test", self._check_test_workspace, px_w=w_bw, px_h=w_bh)
        w_ws_chk.pack(side="right", padx=(0, 8))
        ws_wraps: list[tk.Frame] = [w_this_pc, w_add_conn, w_add_svc, w_ws_addf, w_ws_chk]
        if self._on_open_admin_workspaces is not None:
            w_ws_mgr, self.ws_manage_btn = self._make_fixed_action_btn(ws_foot, "Manage Workspaces", self._on_open_admin_workspaces, px_w=w_bw, px_h=w_bh)
            w_ws_mgr.pack(side="right", padx=(0, 8))
            ws_wraps.append(w_ws_mgr)
        ws_wraps.append(w_ws_save)
        ws_badge = tk.Label(ws_foot, text="Not Verified", bg=PANE_EN_BG, fg=BRAG_HEX["amber"], font=("Segoe UI", 8, "bold"), anchor="w")
        ws_badge.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self._badge_lbls["workspace"] = ws_badge

        self.ws_action_btn_wraps: list[tk.Frame] = ws_wraps
        self._refresh_panel_badge("workspace")
        self._refresh_connection_dropdown()
        self._render_connections_list()
        self._refresh_service_dropdown()
        self._render_services_list()

    def _spx(self, logical_px: int) -> int:
        fn = getattr(self._app, "_px", None)
        if callable(fn):
            try:
                return max(1, int(fn(logical_px)))
            except Exception:
                pass
        return int(logical_px)

    def _btn_font(self) -> tkfont.Font:
        if not hasattr(self, "_action_btn_font"):
            self._action_btn_font = tkfont.Font(root=self._app, family="Segoe UI", size=9, weight="bold")
        return self._action_btn_font

    def _measure_uniform_btn_size(
        self,
        captions: list[str] | tuple[str, ...],
        *,
        min_w: int = 116,
        min_h: int = 30,
    ) -> tuple[int, int]:
        """Compute DPI-aware uniform (width, height) guaranteed to fit every caption without clipping."""
        fnt = self._btn_font()
        pad_x = self._spx(22)
        pad_y = self._spx(10)
        widest = max((fnt.measure(str(c)) for c in captions if c), default=0)
        w = max(self._spx(min_w), widest + pad_x)
        h = max(self._spx(min_h), int(fnt.metrics("linespace")) + pad_y)
        return int(w), int(h)

    def _mk_wrapped_caption(self, parent: tk.Misc, text: str, *, wrap: int | None = None) -> ttk.Label:
        eff_wrap = self._spx(130) if wrap is None else int(wrap)
        return ttk.Label(
            parent,
            text=text,
            font=("Segoe UI", 9, "bold"),
            wraplength=eff_wrap,
            justify="left",
            anchor="w",
        )

    def _build_deployed_capabilities_bar(self, parent: ttk.LabelFrame, scope_kind: str, row: int) -> ttk.Frame:
        """Render wrapped 'Skills, Tools and Templates:' caption (col 0) + left-aligned dropdowns & '+ Add / Request' (col 1..3)."""
        cap_lbl = self._mk_wrapped_caption(parent, "Skills, Tools and Templates:")
        cap_lbl.grid(row=row, column=0, sticky="w", pady=(6, 4))
        bar = ttk.Frame(parent)
        bar.grid(row=row, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=(4, 4))
        for ci in range(3):
            bar.columnconfigure(ci, weight=1, uniform=f"cap_{scope_kind}")
        bar.columnconfigure(3, weight=0)
        entry: dict[str, Any] = {"frame": bar, "caption_lbl": cap_lbl, "descriptions": {}}
        for idx, (key, label) in enumerate((("skills", "Skills"), ("tools", "Tools"), ("templates", "Templates"))):
            lbl = ttk.Label(bar, text=f"{label} (0)", font=("Segoe UI", 8))
            lbl.grid(row=0, column=idx, sticky="w", padx=(0, 6))
            var = tk.StringVar(value="")
            cb = ttk.Combobox(bar, textvariable=var, values=(), state="readonly", width=15)
            cb.grid(row=1, column=idx, sticky="ew", padx=(0, 6), pady=(1, 0))
            cb.bind("<<ComboboxSelected>>", lambda _e, sk=scope_kind, ak=key, v=var: self._on_capability_selected(sk, ak, v.get()))
            entry[f"{key}_lbl"] = lbl
            entry[f"{key}_v"] = var
            entry[f"{key}_cb"] = cb
        add_btn = tk.Button(
            bar, text="+ Add / Request", font=("Segoe UI", 8, "bold"),
            bg="#e6e6e6", fg="#000000", relief="raised", bd=1, padx=8, pady=2, cursor="hand2",
            command=lambda sk=scope_kind: self._open_capability_request_dialog(sk),
        )
        add_btn.grid(row=1, column=3, sticky="e", padx=(2, 0), pady=(1, 0))
        entry["add_btn"] = add_btn
        self._cap_bars[scope_kind] = entry
        pfx = {"project": "proj", "workspace": "ws", "task": "task"}[scope_kind]
        setattr(self, f"{pfx}_cap_caption_lbl", cap_lbl)
        setattr(self, f"{pfx}_skills_cb", entry["skills_cb"])
        setattr(self, f"{pfx}_tools_cb", entry["tools_cb"])
        setattr(self, f"{pfx}_templates_cb", entry["templates_cb"])
        setattr(self, f"{pfx}_cap_add_btn", add_btn)
        return bar

    def _on_capability_selected(self, scope_kind: str, bucket: str, name: str) -> None:
        if bucket in ("skills", "tools"):
            self._apply_capability_filter(scope_kind)
        info = self._cap_bars.get(scope_kind) or {}
        prefix = {"skills": "skill", "tools": "tool", "templates": "template"}.get(bucket, "skill")
        desc = (info.get("descriptions") or {}).get(f"{prefix}:{name}", "")
        if desc:
            self._set_panel_badge(scope_kind, f"{prefix.title()} '{name}': {desc[:110]}", "blue")

    def _apply_capability_filter(self, scope_kind: str) -> dict[str, Any]:
        """Dynamically filter Tools by the active Skill, and Templates by active Skill + Tool."""
        bar = self._cap_bars.get(scope_kind)
        caps = self._cap_data.get(scope_kind)
        if not bar or not caps:
            return {}
        sel_sk = bar["skills_v"].get().strip()
        sel_tl = bar["tools_v"].get().strip()
        filt = bk.filter_capabilities_for_selection(caps, selected_skill=sel_sk, selected_tool=sel_tl)
        disp_tools = list(filt.get("display_tools") or [])
        disp_tpls = list(filt.get("display_templates") or [])
        tool_opts = (["All Tools"] + disp_tools) if disp_tools else ["(none)"]
        bar["tools_lbl"].configure(text=f"Tools ({len(disp_tools)})")
        bar["tools_cb"].configure(values=tool_opts)
        if bar["tools_v"].get() not in tool_opts:
            bar["tools_v"].set("All Tools" if disp_tools else "(none)")
            if sel_tl and sel_tl != "All Tools":
                filt = bk.filter_capabilities_for_selection(caps, selected_skill=sel_sk, selected_tool="")
                disp_tpls = list(filt.get("display_templates") or [])
        bar["templates_lbl"].configure(text=f"Templates ({len(disp_tpls)})")
        bar["templates_cb"].configure(values=disp_tpls or ["(none)"])
        if bar["templates_v"].get() not in disp_tpls:
            bar["templates_v"].set(disp_tpls[0] if disp_tpls else "(none)")
        return filt

    def _capability_context_for(self, scope_kind: str) -> dict[str, Any]:
        hi_pt, subs = proj.normalize_project_type_and_subcategories(
            self.pt_v.get().strip() or "IT Services", self.get_selected_subcategories(),
        )
        pdir = self.pd_v.get().strip()
        wname = self.wn_v.get().strip() or "This PC"
        trec = self._active_task_record() if hasattr(self, "_active_task_record") else None
        tdir = str((trec or {}).get("task_dir") or "")
        scope_key = pdir if scope_kind == "project" else (wname if scope_kind == "workspace" else (tdir or self.tt_v.get().strip()))
        scope_label = self.pn_v.get().strip() if scope_kind == "project" else (wname if scope_kind == "workspace" else (self.tt_v.get().strip() or "Task"))
        return {
            "project_type": hi_pt,
            "subcategories": subs,
            "workspace_os": self.wo_v.get().strip() or "Windows",
            "connections": list(self._connections or []),
            "services": [str(s.get("name") or s.get("service_name") or "") for s in (self._services or [])],
            "scope_key": scope_key,
            "scope_label": scope_label or scope_kind.title(),
            "project_dir": pdir,
        }

    def refresh_deployed_capabilities(self, scope_kind: str | None = None) -> dict[str, dict[str, Any]]:
        """Populate plain-English Skills / Tools / Templates dropdowns with dynamic Skill -> Tool -> Template filtering."""
        targets = [scope_kind] if scope_kind else list(self._cap_bars.keys())
        out: dict[str, dict[str, Any]] = {}
        for sk in targets:
            bar = self._cap_bars.get(sk)
            if not bar:
                continue
            caps = bk.get_deployed_capabilities(sk, self._capability_context_for(sk), app_root=self._app_root)
            pend = self._pending_attachments.get(sk) or {}
            bar["descriptions"] = dict(caps.get("descriptions") or {})
            for key, kind_s in (("skills", "skill"), ("tools", "tool"), ("templates", "template")):
                vals = list(caps.get(key) or [])
                for extra in pend.get(key) or []:
                    if extra not in vals:
                        vals.append(extra)
                caps[key] = vals
                caps[f"display_{key}"] = [bk.capability_friendly_label(kind_s, v) for v in vals]
            self._cap_data[sk] = caps
            disp_sk = list(caps.get("display_skills") or [])
            sk_opts = (["All Skills"] + disp_sk) if disp_sk else ["(none)"]
            bar["skills_lbl"].configure(text=f"Skills ({len(disp_sk)})")
            bar["skills_cb"].configure(values=sk_opts)
            if bar["skills_v"].get() not in sk_opts:
                bar["skills_v"].set("All Skills" if disp_sk else "(none)")
            self._apply_capability_filter(sk)
            out[sk] = caps
        return out

    def request_capability_for(self, scope_kind: str, asset_kind: str, query: str) -> dict[str, Any]:
        """Attach an existing app Skill/Tool/Template or send a FOSS sourcing request to Cline."""
        ctx = self._capability_context_for(scope_kind)
        res = bk.attach_or_request_capability(
            scope_kind, asset_kind, query,
            scope_key=str(ctx.get("scope_key") or ""), context=ctx, app_root=self._app_root,
        )
        self._last_capability_request = res
        if res.get("action") == "attached":
            bucket = {"skill": "skills", "tool": "tools", "template": "templates"}.get(asset_kind.strip().lower(), "skills")
            aname = str(res.get("asset_name") or "").strip()
            if aname and aname not in self._pending_attachments[scope_kind][bucket]:
                self._pending_attachments[scope_kind][bucket].append(aname)
            self.refresh_deployed_capabilities(scope_kind)
            bar = self._cap_bars.get(scope_kind)
            if bar and aname:
                flbl = bk.capability_friendly_label(asset_kind.strip().lower(), aname)
                if bucket == "skills":
                    bar["skills_v"].set(flbl)
                    self._apply_capability_filter(scope_kind)
                elif bucket == "tools":
                    bar["skills_v"].set("All Skills")
                    self._apply_capability_filter(scope_kind)
                    bar["tools_v"].set(flbl)
                    self._apply_capability_filter(scope_kind)
                else:
                    bar["templates_v"].set(flbl)
            self._set_panel_badge(scope_kind, str(res.get("summary") or "Attached."), "green")
        elif res.get("action") == "ai_request":
            self._set_panel_badge(scope_kind, str(res.get("summary") or "Sent to Cline."), "amber")
            if (not getattr(self._app, "_start_hidden", False)) and callable(self._on_send_to_cline):
                self._on_send_to_cline({
                    "item_type": "Task",
                    "title": f"Deploy FOSS {asset_kind}: {query}",
                    "project_name": self.pn_v.get().strip() or "Project",
                    "project_type": ctx.get("project_type") or "IT Services",
                    "project_folder": ctx.get("project_dir") or str(self._app_root),
                    "description": str(res.get("prompt") or ""),
                    "how_to_check_test": f"Confirm FOSS {asset_kind} '{query}' is deployed, verified, and listed in the {scope_kind.title()} dropdown.",
                })
        return res

    def _open_capability_request_dialog(self, scope_kind: str) -> None:
        """Compact dialog to attach an existing Skill/Tool/Template or request a FOSS AI deployment."""
        dlg = tk.Toplevel(self._app)
        dlg.title(f"Add / Request Skill, Tool, or Template — {scope_kind.title()}")
        dlg.transient(self._app)
        dlg.grab_set()
        dlg.resizable(False, False)
        frm = ttk.Frame(dlg, padding=14)
        frm.pack(fill="both", expand=True)
        ttk.Label(
            frm,
            text="Pick an existing Skill, Tool, or Template to attach instantly — or type any new need\nand AI will source/create and deploy a Free & Open Source (FOSS) solution.",
            font=("Segoe UI", 8), justify="left",
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))
        cat = bk.list_catalog_assets(self._app_root)
        def _friendly_vals(k_name: str) -> list[str]:
            bkey = {"Skill": "skills", "Tool": "tools", "Template": "templates"}[k_name]
            ak = k_name.lower()
            return sorted({bk.capability_friendly_label(ak, cid) for cid in cat[bkey].keys()}, key=lambda s: s.lower())
        kind_v = tk.StringVar(value="Skill")
        query_v = tk.StringVar(value="")
        ttk.Label(frm, text="Type:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", pady=4)
        k_cb = ttk.Combobox(frm, textvariable=kind_v, values=("Skill", "Tool", "Template"), state="readonly", width=18)
        k_cb.grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=4)
        ttk.Label(frm, text="Select or Describe:", font=("Segoe UI", 9, "bold")).grid(row=2, column=0, sticky="w", pady=4)
        q_cb = ttk.Combobox(frm, textvariable=query_v, values=_friendly_vals("Skill"), width=44)
        q_cb.grid(row=2, column=1, sticky="ew", padx=(8, 0), pady=4)
        k_cb.bind("<<ComboboxSelected>>", lambda _e: q_cb.configure(values=_friendly_vals(kind_v.get())))
        btns = ttk.Frame(frm)
        btns.grid(row=3, column=0, columnspan=2, sticky="e", pady=(12, 0))
        def _submit() -> None:
            q = query_v.get().strip()
            if not q:
                return
            dlg.destroy()
            self.request_capability_for(scope_kind, kind_v.get(), q)
        ttk.Button(btns, text="Cancel", command=dlg.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(btns, text="Attach / Request", command=_submit).pack(side="right")
        q_cb.focus_set()


    def _build_project_card(self, parent: tk.Misc) -> None:
        col0_w = self._spx(136)
        col2_w = self._spx(136)
        p_bw, p_bh = self._measure_uniform_btn_size(
            ("Browse...", "Sync to GitHub", "GitHub Desktop", "Check / Test", "Verify / Save"),
            min_w=116,
            min_h=30,
        )
        c3 = ttk.LabelFrame(parent, text="Project Details", padding=(16, 12))
        self._proj_card = c3
        c3.columnconfigure(0, minsize=col0_w)
        c3.columnconfigure(1, weight=1, uniform="pcol")
        c3.columnconfigure(2, minsize=col2_w)
        c3.columnconfigure(3, weight=1, uniform="pcol")
        c3.rowconfigure(9, weight=1)

        self._proj_lock_bar, self._proj_lock_lbl, self.proj_unlock_btn = self._build_lock_banner(c3, "project")
        self._proj_lock_bar.grid(row=0, column=0, columnspan=4, sticky="ew", pady=(0, 8))
        self._proj_lock_bar.grid_remove()

        self._mk_wrapped_caption(c3, "Project Name *:").grid(row=1, column=0, sticky="w", pady=8)
        self.proj_name_ent = ttk.Entry(c3, textvariable=self.pn_v, width=26)
        self.proj_name_ent.grid(row=1, column=1, sticky="ew", padx=(8, 18), pady=8)
        self._mk_wrapped_caption(c3, "Project Type *:").grid(row=1, column=2, sticky="w", pady=8)
        pt_row = ttk.Frame(c3)
        pt_row.grid(row=1, column=3, sticky="ew", padx=(8, 0), pady=8)
        pt_vals = proj.list_project_types(self._custom_project_types)
        if self.pt_v.get().strip() and self.pt_v.get().strip() not in pt_vals:
            pt_vals.append(self.pt_v.get().strip())
        pt_cb = ttk.Combobox(pt_row, textvariable=self.pt_v, values=pt_vals, state="readonly", width=20)
        pt_cb.pack(side="left", fill="x", expand=True)
        self.proj_add_type_btn = tk.Button(
            pt_row, text="+", command=self._add_custom_project_type,
            font=self._btn_font(), relief="raised", bd=1, cursor="hand2",
            bg="#e6e6e6", fg="#000000", activebackground="#d6d6d6", width=3,
        )
        self.proj_add_type_btn.pack(side="right", padx=(4, 0))
        self.proj_type_cb = pt_cb

        self._mk_wrapped_caption(c3, "Project Folder *:").grid(row=2, column=0, sticky="w", pady=8)
        pd_row = ttk.Frame(c3)
        pd_row.grid(row=2, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=8)
        w_p_browse, self.proj_browse_btn = self._make_fixed_action_btn(
            pd_row, "Browse...", self._pick_project_dir, px_w=p_bw, px_h=p_bh,
        )
        w_p_browse.pack(side="right", padx=(8, 0))
        self.proj_dir_ent = ttk.Entry(pd_row, textvariable=self.pd_v, width=42)
        self.proj_dir_ent.pack(side="left", fill="x", expand=True)

        self._mk_wrapped_caption(c3, "Project Template:").grid(row=3, column=0, sticky="w", pady=8)
        self.ptpl_cb = ttk.Combobox(c3, textvariable=self.ptpl_v, state="readonly", width=44)
        self.ptpl_cb.grid(row=3, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=8)
        self.ptpl_cb.bind("<<ComboboxSelected>>", lambda _e: None if self.is_key_fields_locked("project") else self._on_template_selected("project"))

        # Row 4: Skills, Tools and Templates bar directly under Project Template (left edge of Skills aligned with col 1)
        self._build_deployed_capabilities_bar(c3, "project", row=4)

        # Row 5: Compact 3-column Focus Areas (starter bundles driving Skills, Tools & Templates above)
        self._mk_wrapped_caption(c3, "Project Focus Areas:").grid(row=5, column=0, sticky="nw", pady=(6, 4))
        self._proj_subcats_frame = ttk.Frame(c3)
        self._proj_subcats_frame.grid(row=5, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=(4, 4))
        for _ci in range(3):
            self._proj_subcats_frame.columnconfigure(_ci, weight=1)

        # Row 6: User-Friendly Project Summary (multi-line, readable) + Clear Plain-English Options
        self._proj_scope_caption_lbl = self._mk_wrapped_caption(c3, "Project Summary & Options:")
        self._proj_scope_caption_lbl.grid(row=6, column=0, sticky="nw", pady=(4, 4))
        scope_box = ttk.Frame(c3)
        scope_box.grid(row=6, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=(4, 4))
        sc_top = ttk.Frame(scope_box)
        sc_top.pack(fill="x")
        sc_txt_wrap = ttk.Frame(sc_top)
        sc_txt_wrap.pack(side="left", fill="x", expand=True)
        self.proj_scope_txt = tk.Text(
            sc_txt_wrap, height=3, wrap="word", font=("Segoe UI", 9),
            bg=UI_CARD_BG, fg="#000000", bd=1, relief="sunken",
        )
        sc_sb = ttk.Scrollbar(sc_txt_wrap, orient="vertical", command=self.proj_scope_txt.yview)
        self.proj_scope_txt.configure(yscrollcommand=sc_sb.set)
        self.proj_scope_txt.pack(side="left", fill="both", expand=True)
        sc_sb.pack(side="right", fill="y")
        self.proj_scope_ent = self.proj_scope_txt
        init_scope_txt = self._format_scope_for_display(self.p_scope_v.get())
        if init_scope_txt:
            self.proj_scope_txt.insert("1.0", init_scope_txt)
        self.proj_scope_txt.bind("<KeyRelease>", self._on_scope_text_key)
        self.p_scope_v.trace_add("write", self._on_scope_var_changed)

        sc_btns = ttk.Frame(sc_top)
        sc_btns.pack(side="right", fill="y", padx=(6, 0))
        self.proj_ai_provision_btn = tk.Button(
            sc_btns, text="Auto-Setup Tools", command=self._run_ai_scope_provisioning,
            font=("Segoe UI", 8, "bold"), relief="raised", bd=1, cursor="hand2",
            bg="#dbeafe", fg="#0c2d57", activebackground="#bfdbfe", padx=8, pady=2,
        )
        self.proj_ai_provision_btn.pack(fill="x", pady=(0, 3))
        self.proj_add_sub_btn = tk.Button(
            sc_btns, text="+ Sub-Project", command=lambda: self._on_add_subproject() if callable(self._on_add_subproject) else None,
            font=("Segoe UI", 8, "bold"), relief="raised", bd=1, cursor="hand2",
            bg="#e6e6e6", fg="#000000", activebackground="#d6d6d6", padx=8, pady=2,
        )
        if callable(self._on_add_subproject):
            self.proj_add_sub_btn.pack(fill="x")
        sc_opt = ttk.Frame(scope_box)
        sc_opt.pack(fill="x", pady=(5, 0))
        self.proj_standalone_chk = ttk.Checkbutton(
            sc_opt, text="Package as Standalone Windows App",
            variable=self.p_standalone_v, command=self._on_standalone_toggle,
        )
        self.proj_standalone_chk.pack(side="left")
        self.proj_build_exe_btn = tk.Button(
            sc_opt, text="Build Windows App (.exe)", command=self._trigger_build_standalone_exe,
            font=("Segoe UI", 8, "bold"), relief="raised", bd=1, cursor="hand2",
            bg="#dcfce7", fg="#14532d", activebackground="#bbf7d0", padx=8, pady=1,
        )
        if callable(self._on_build_standalone_exe):
            self.proj_build_exe_btn.pack(side="left", padx=(8, 0))
            self._sync_build_exe_btn()
        self._proj_ide_wrap = ttk.Frame(sc_opt)
        ttk.Label(self._proj_ide_wrap, text="Code Editor:", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(12, 4))
        self.proj_ide_cb = ttk.Combobox(
            self._proj_ide_wrap, textvariable=self.p_ide_v, values=list(proj.PREFERRED_IDES), state="readonly", width=18,
        )
        self.proj_ide_cb.pack(side="left")
        self._render_project_subcategories()

        self._proj_ai_row = ttk.Frame(c3)
        self._mk_wrapped_caption(self._proj_ai_row, "Describe Project:").pack(side="left")
        w_p_gen, self.proj_ai_gen_btn = self._make_fixed_action_btn(
            self._proj_ai_row, "Generate Template", lambda: self._run_ai_template("project"), px_w=p_bw, px_h=p_bh,
        )
        w_p_gen.pack(side="right", padx=(6, 0))
        self.proj_ai_save_chk = ttk.Checkbutton(self._proj_ai_row, text="Save", variable=self.proj_ai_save_v)
        self.proj_ai_save_chk.pack(side="right", padx=(6, 0))
        self.proj_ai_desc_ent = ttk.Entry(self._proj_ai_row, textvariable=self.proj_ai_desc_v, width=32)
        self.proj_ai_desc_ent.pack(side="left", fill="x", expand=True, padx=(8, 0))

        self._proj_ai_status_lbl = ttk.Label(c3, textvariable=self.proj_ai_status_v, font=("Segoe UI", 8))
        self._proj_fields_frame = ttk.Frame(c3)
        self._proj_fields_frame.grid(row=9, column=0, columnspan=4, sticky="nsew", pady=(4, 6))
        self._proj_fields_frame.columnconfigure(0, minsize=col0_w)
        self._proj_fields_frame.columnconfigure(1, weight=1, uniform="pcol")
        self._proj_fields_frame.columnconfigure(2, minsize=col2_w)
        self._proj_fields_frame.columnconfigure(3, weight=1, uniform="pcol")
        self._build_project_github_and_footer(c3, pt_cb, [w_p_browse], btn_w=p_bw, btn_h=p_bh)

    def _build_project_github_and_footer(
        self,
        c3: ttk.LabelFrame,
        pt_cb: ttk.Combobox,
        leading_wraps: list[tk.Frame],
        *,
        btn_w: int = 160,
        btn_h: int = 34,
    ) -> None:
        # GitHub Repository rows placed directly on the same 4-column grid (no nested frame offset, no hide/unhide)
        gh_hdr = ttk.Frame(c3)
        gh_hdr.grid(row=10, column=0, columnspan=4, sticky="ew", pady=(10, 4))
        ttk.Label(gh_hdr, text="GitHub Repository", font=("Segoe UI", 9, "bold"), foreground="#0c2d57").pack(side="left")
        ttk.Separator(gh_hdr, orient="horizontal").pack(side="left", fill="x", expand=True, padx=(10, 0))
        self._gh_box = gh_hdr

        self._mk_wrapped_caption(c3, "GitHub Repo URL:").grid(row=11, column=0, sticky="w", pady=7)
        self.proj_gh_url_ent = ttk.Entry(c3, textvariable=self.pg_url_v, width=48)
        self.proj_gh_url_ent.grid(row=11, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=7)

        self._mk_wrapped_caption(c3, "GitHub Folder:").grid(row=12, column=0, sticky="w", pady=7)
        gh_dir_row = ttk.Frame(c3)
        gh_dir_row.grid(row=12, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=7)
        w_gh_browse, self.proj_gh_browse_btn = self._make_fixed_action_btn(
            gh_dir_row, "Browse...", self._pick_github_dir, px_w=btn_w, px_h=btn_h,
        )
        w_gh_browse.pack(side="right", padx=(8, 0))
        self.proj_gh_dir_ent = ttk.Entry(gh_dir_row, textvariable=self.pg_dir_v, width=40)
        self.proj_gh_dir_ent.pack(side="left", fill="x", expand=True)

        # Row 13: Full-width GitHub status text (never collides with or crushes action buttons)
        self._mk_wrapped_caption(c3, "GitHub Status:").grid(row=13, column=0, sticky="w", pady=(7, 3))
        self.proj_gh_status_lbl = tk.Label(
            c3, textvariable=self.pg_status_v, bg=PANE_EN_BG, fg="#334155",
            font=("Segoe UI", 8), anchor="w", justify="left",
        )
        self.proj_gh_status_lbl.grid(row=13, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=(7, 3))

        # Row 14: Right-aligned GitHub action buttons — Sync to GitHub (auto-audits) | GitHub Desktop
        gh_act = ttk.Frame(c3)
        gh_act.grid(row=14, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=(2, 6))
        self._gh_act_bar = gh_act
        w_gh_desk, self.proj_gh_desktop_btn = self._make_fixed_action_btn(
            gh_act, "GitHub Desktop", self._open_project_github_desktop, px_w=btn_w, px_h=btn_h,
        )
        w_gh_desk.pack(side="right")
        w_gh_sync, self.proj_gh_sync_btn = self._make_fixed_action_btn(
            gh_act, "Sync to GitHub", self._sync_project_to_github, px_w=btn_w, px_h=btn_h,
        )
        w_gh_sync.pack(side="right", padx=(0, 8))

        # Row 15: Clean Footer Action Bar (pack right-side buttons BEFORE expanding status badge so buttons never shrink)
        p_foot = ttk.Frame(c3)
        p_foot.grid(row=15, column=0, columnspan=4, sticky="ew", pady=(8, 2))
        w_p_save, self.verify_proj_btn = self._make_fixed_action_btn(
            p_foot, "Verify / Save", self._verify_save_project, px_w=btn_w, px_h=btn_h, accent=True,
        )
        w_p_save.pack(side="right")
        w_p_chk, self.check_proj_btn = self._make_fixed_action_btn(
            p_foot, "Check / Test", self._check_test_project_folders, px_w=btn_w, px_h=btn_h,
        )
        w_p_chk.pack(side="right", padx=(0, 8))
        p_badge = tk.Label(p_foot, text="Not Verified", bg=PANE_EN_BG, fg=BRAG_HEX["amber"], font=("Segoe UI", 8, "bold"), anchor="w")
        p_badge.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self._badge_lbls["project"] = p_badge

        self.proj_action_btn_wraps: list[tk.Frame] = list(leading_wraps) + [
            w_gh_browse, w_gh_sync, w_gh_desk, w_p_chk, w_p_save,
        ]
        self._refresh_panel_badge("project")
        pt_cb.bind("<<ComboboxSelected>>", self._on_project_type_change)
        self._refresh_github_status_label()
        self._sync_github_button_states()

    def _pick_github_dir(self) -> None:
        init_d = self.pg_dir_v.get().strip() or r"C:\Development\GitHub"
        d = filedialog.askdirectory(parent=self._app, title="Select Local GitHub Repository Folder", initialdir=init_d if Path(init_d).is_dir() else str(self._app_root))
        if d:
            self.pg_dir_v.set(d)
            self._refresh_github_status_label()
            self._sync_github_button_states()
            self._mark_dirty("project")

    @staticmethod
    def _set_action_btn_enabled(btn: tk.Button | None, enabled: bool) -> None:
        if btn is None or not btn.winfo_exists():
            return
        target_st = "normal" if enabled else "disabled"
        try:
            if str(btn.cget("state")) != target_st:
                btn.configure(state=target_st)
            btn.configure(
                bg=("#e6e6e6" if enabled else "#f4f4f4"),
                fg=("#000000" if enabled else "#888888"),
                relief=("raised" if enabled else "flat"),
                cursor=("hand2" if enabled else "arrow"),
            )
        except tk.TclError:
            pass

    def _sync_github_button_states(self) -> None:
        gdir = self.pg_dir_v.get().strip() if hasattr(self, "pg_dir_v") else ""
        sync_ok = bool(gdir) and Path(gdir).is_dir()
        ghd_ok = bool(bk.find_github_desktop_exe())
        self._set_action_btn_enabled(getattr(self, "proj_gh_sync_btn", None), sync_ok)
        self._set_action_btn_enabled(getattr(self, "proj_gh_desktop_btn", None), ghd_ok)

    def _refresh_github_status_label(self) -> None:
        gdir = self.pg_dir_v.get().strip()
        if not gdir:
            self.pg_status_v.set("Optional: set GitHub Repo URL & local GitHub Desktop folder.")
            self._sync_github_button_states()
            return
        try:
            st = bk.get_github_repo_status(gdir, app_root=self._app_root)
            self.pg_status_v.set(st.get("summary") or "Ready")
        except Exception as ex:
            self.pg_status_v.set(f"Git check: {ex}")
        self._sync_github_button_states()

    def _sync_project_to_github(self) -> dict[str, Any] | None:
        pdir = self.pd_v.get().strip()
        gdir = self.pg_dir_v.get().strip()
        gurl = self.pg_url_v.get().strip()
        if not pdir or not gdir:
            self._report_panel_validation("project", False, "Set both Project Folder and an existing GitHub Folder before syncing.")
            return None
        if not Path(gdir).is_dir():
            self._report_panel_validation("project", False, f"GitHub Folder does not exist: {gdir}")
            return None
        res = bk.sync_workspace_to_github_folder(
            pdir, gdir, remote_url=gurl, app_root=self._app_root, require_existing_dest=True,
        )
        self.pg_status_v.set(str(res.get("summary") or ""))
        self._report_panel_validation("project", bool(res.get("ok")), str(res.get("summary") or ""))
        return res

    def _open_project_github_desktop(self) -> None:
        if not bk.find_github_desktop_exe():
            self._sync_github_button_states()
            return
        target = self.pg_dir_v.get().strip() or self.pd_v.get().strip()
        ok, msg = bk.open_in_github_desktop(target)
        self.pg_status_v.set(msg)
        if not ok:
            self._report_panel_validation("project", False, msg)

    def _make_fixed_action_btn(
        self,
        parent: tk.Misc,
        text: str,
        cmd: Callable[[], Any],
        *,
        px_w: int = 120,
        px_h: int = 34,
        accent: bool = False,
    ) -> tuple[tk.Frame, tk.Button]:
        fnt = self._btn_font()
        eff_w = max(int(px_w), fnt.measure(text) + self._spx(22))
        eff_h = max(int(px_h), int(fnt.metrics("linespace")) + self._spx(10))
        wrap = tk.Frame(parent, width=eff_w, height=eff_h, bg=PANE_EN_BG)
        wrap.pack_propagate(False)
        bg = "#dbeafe" if accent else "#e6e6e6"
        fg = "#0c2d57" if accent else "#000000"
        act = "#bfdbfe" if accent else "#d6d6d6"
        btn = tk.Button(
            wrap, text=text, command=cmd,
            font=fnt, relief="raised", bd=1, cursor="hand2",
            bg=bg, fg=fg, activebackground=act, activeforeground=fg,
        )
        btn.pack(fill="both", expand=True)
        return wrap, btn

    def _build_task_card(self, parent: tk.Misc) -> None:
        col0_w = self._spx(136)
        c4 = ttk.LabelFrame(parent, text="Task Details", padding=(14, 10))
        self._task_card = c4
        c4.columnconfigure(0, minsize=col0_w)
        c4.columnconfigure(1, weight=1)
        c4.columnconfigure(3, weight=1)
        c4.rowconfigure(7, weight=2)
        c4.rowconfigure(9, weight=1)

        top_bar = ttk.Frame(c4)
        top_bar.grid(row=0, column=0, columnspan=4, sticky="ew", pady=(0, 8))
        self.task_parent_var = tk.StringVar(value="Attached Parent: Project")
        self.task_parent_lbl = tk.Label(
            top_bar, textvariable=self.task_parent_var, bg="#e8eef6", fg="#0c2d57",
            font=("Segoe UI", 10, "bold"), anchor="w", padx=8, pady=4,
        )
        self.task_parent_lbl._keep_bg = True
        self.task_parent_lbl.pack(side="left", fill="x", expand=True, padx=(0, 8))
        tk.Label(
            top_bar, textvariable=self.t_dates_v, bg=PANE_EN_BG, fg="#495057",
            font=("Segoe UI", 9), anchor="e",
        ).pack(side="right")

        meta_row = ttk.Frame(c4)
        meta_row.grid(row=1, column=0, columnspan=4, sticky="ew", pady=4)
        meta_row.columnconfigure(0, minsize=col0_w)
        for ci in (1, 3, 5):
            meta_row.columnconfigure(ci, weight=1)
        self._mk_wrapped_caption(meta_row, "Item Type *:").grid(row=0, column=0, sticky="w")
        self.task_type_cb = ttk.Combobox(
            meta_row, textvariable=self.t_type_v, values=WORK_ITEM_TYPES, state="readonly", width=20,
        )
        self.task_type_cb.grid(row=0, column=1, sticky="ew", padx=(8, 12))
        self.task_type_cb.bind("<<ComboboxSelected>>", lambda _e: self._sync_task_card_header())

        ttk.Label(meta_row, text="Priority:", font=("Segoe UI", 9, "bold")).grid(row=0, column=2, sticky="w")
        self.task_prio_cb = ttk.Combobox(
            meta_row, textvariable=self.t_prio_v, values=WORK_ITEM_PRIORITIES, state="readonly", width=11,
        )
        self.task_prio_cb.grid(row=0, column=3, sticky="ew", padx=(6, 12))

        ttk.Label(meta_row, text="Status:", font=("Segoe UI", 9, "bold")).grid(row=0, column=4, sticky="w")
        self.task_status_cb = ttk.Combobox(
            meta_row, textvariable=self.t_status_v, values=WORK_ITEM_STATUSES, state="readonly", width=13,
        )
        self.task_status_cb.grid(row=0, column=5, sticky="ew", padx=(6, 0))
        self.task_status_cb.bind("<<ComboboxSelected>>", lambda _e: self._sync_task_card_header())

        self._mk_wrapped_caption(c4, "Title / Summary *:").grid(row=2, column=0, sticky="w", pady=5)
        self.task_title_ent = ttk.Entry(c4, textvariable=self.tt_v, width=48)
        self.task_title_ent.grid(row=2, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=5)

        self.task_area_lbl = self._mk_wrapped_caption(c4, "Application Area:")
        self.task_area_lbl.grid(row=3, column=0, sticky="w", pady=4)
        areas = ("",) + tuple(sorted(bk.ENHANCEMENT_AREA_ELEMENTS.keys(), key=lambda s: s.lower()))
        self.task_area_cb = ttk.Combobox(
            c4, textvariable=self.t_area_v, values=areas, state="readonly", width=22,
        )
        self.task_area_cb.grid(row=3, column=1, sticky="ew", padx=(8, 12), pady=4)
        self.task_area_cb.bind("<<ComboboxSelected>>", lambda _e: self._sync_task_ui_elements_for_area())

        self.task_elem_lbl = ttk.Label(c4, text="UI Element:", font=("Segoe UI", 9, "bold"))
        self.task_elem_lbl.grid(row=3, column=2, sticky="w", pady=4)
        self.task_elem_cb = ttk.Combobox(
            c4, textvariable=self.t_elem_v, values=("",), state="readonly", width=22,
        )
        self.task_elem_cb.grid(row=3, column=3, sticky="ew", padx=(6, 0), pady=4)

        self._mk_wrapped_caption(c4, "Template:").grid(row=4, column=0, sticky="w", pady=4)
        self.tpl_cb = ttk.Combobox(c4, textvariable=self.tpl_v, state="readonly", width=44)
        self.tpl_cb.grid(row=4, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=4)
        self.tpl_cb.bind("<<ComboboxSelected>>", lambda _e: self._on_template_selected("task"))

        # Compact Schedule row: One-Off vs. Scheduled (shown ONLY for Task; hidden for Issue / Error / Enhancement)
        self.task_sched_lbl = self._mk_wrapped_caption(c4, "Task Mode:")
        self.task_sched_lbl.grid(row=5, column=0, sticky="w", pady=4)
        sched_row = ttk.Frame(c4)
        self._task_sched_row = sched_row
        sched_row.grid(row=5, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=4)
        self.task_sched_type_cb = ttk.Combobox(
            sched_row, textvariable=self.t_sched_type_v, values=TASK_SCHEDULE_TYPES, state="readonly", width=13,
        )
        self.task_sched_type_cb.pack(side="left")
        self.task_sched_type_cb.bind("<<ComboboxSelected>>", lambda _e: self._sync_task_schedule_row(auto_status=True))
        self._task_sched_opts = ttk.Frame(sched_row)
        ttk.Label(self._task_sched_opts, text="Cadence:", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(12, 6))
        self.task_sched_cad_cb = ttk.Combobox(
            self._task_sched_opts, textvariable=self.t_sched_cad_v, values=TASK_SCHEDULE_CADENCES, state="readonly", width=12,
        )
        self.task_sched_cad_cb.pack(side="left")
        ttk.Label(self._task_sched_opts, text="At (opt):", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(12, 6))
        self.task_sched_time_ent = ttk.Entry(self._task_sched_opts, textvariable=self.t_sched_time_v, width=12)
        self.task_sched_time_ent.pack(side="left")
        self._sync_task_schedule_row(auto_status=False)

        t_bw, t_bh = self._measure_uniform_btn_size(
            ("Add Folder", "Check / Test", "Verify / Save", "Mark Closed", "Reopen", "Send to Cline", "Diagnose & Repair"),
            min_w=116,
            min_h=30,
        )
        self._task_ai_row = ttk.Frame(c4)
        ttk.Label(self._task_ai_row, text="Describe Item:", font=("Segoe UI", 8, "bold")).pack(side="left")
        w_t_gen, self.task_ai_gen_btn = self._make_fixed_action_btn(
            self._task_ai_row, "Generate Template", lambda: self._run_ai_template("task"), px_w=t_bw, px_h=t_bh,
        )
        w_t_gen.pack(side="right", padx=(6, 0))
        ttk.Checkbutton(self._task_ai_row, text="Save", variable=self.task_ai_save_v).pack(side="right", padx=(6, 0))
        ttk.Entry(self._task_ai_row, textvariable=self.task_ai_desc_v, width=36).pack(side="left", fill="x", expand=True, padx=(4, 0))
        self._task_ai_status_lbl = ttk.Label(c4, textvariable=self.task_ai_status_v, font=("Segoe UI", 8))

        self._build_task_card_body(c4, col0_w=col0_w, btn_w=t_bw, btn_h=t_bh)

    def _build_task_card_body(self, c4: ttk.LabelFrame, *, col0_w: int = 180, btn_w: int = 140, btn_h: int = 34) -> None:
        self.task_desc_lbl = self._mk_wrapped_caption(c4, "Details / Description:")
        self.task_desc_lbl.grid(row=7, column=0, sticky="nw", pady=5)
        desc_wrap = ttk.Frame(c4)
        desc_wrap.grid(row=7, column=1, columnspan=3, sticky="nsew", padx=(8, 0), pady=5)
        desc_wrap.columnconfigure(0, weight=1)
        desc_wrap.rowconfigure(0, weight=1)
        self.task_desc_txt = tk.Text(
            desc_wrap, height=3, wrap="word", font=("Segoe UI", 9),
            bg=UI_CARD_BG, fg="#000000", bd=1, relief="sunken",
        )
        desc_sb = ttk.Scrollbar(desc_wrap, orient="vertical", command=self.task_desc_txt.yview)
        self.task_desc_txt.configure(yscrollcommand=desc_sb.set)
        self.task_desc_txt.grid(row=0, column=0, sticky="nsew")
        desc_sb.grid(row=0, column=1, sticky="ns")
        self.task_desc_txt.bind("<KeyRelease>", lambda _e: self._mark_dirty("task"))

        self._task_fields_frame = ttk.Frame(c4)
        self._task_fields_frame.grid(row=8, column=0, columnspan=4, sticky="ew", pady=(2, 2))
        self._task_fields_frame.columnconfigure(0, minsize=col0_w)
        self._task_fields_frame.columnconfigure(1, weight=1)

        self.task_check_test_lbl = self._mk_wrapped_caption(c4, "How to Check / Test:")
        self.task_check_test_lbl.grid(row=9, column=0, sticky="nw", pady=5)
        notes_wrap = ttk.Frame(c4)
        notes_wrap.grid(row=9, column=1, columnspan=3, sticky="nsew", padx=(8, 0), pady=5)
        notes_wrap.columnconfigure(0, weight=1)
        notes_wrap.rowconfigure(0, weight=1)
        self.task_notes_txt = tk.Text(
            notes_wrap, height=2, wrap="word", font=("Segoe UI", 9),
            bg=UI_CARD_BG, fg="#000000", bd=1, relief="sunken",
        )
        self.task_check_test_txt = self.task_notes_txt
        notes_sb = ttk.Scrollbar(notes_wrap, orient="vertical", command=self.task_notes_txt.yview)
        self.task_notes_txt.configure(yscrollcommand=notes_sb.set)
        self.task_notes_txt.grid(row=0, column=0, sticky="nsew")
        notes_sb.grid(row=0, column=1, sticky="ns")
        self.task_notes_txt.bind("<KeyRelease>", lambda _e: self._mark_dirty("task"))

        self._mk_wrapped_caption(c4, "Attached Folders:").grid(row=10, column=0, sticky="w", pady=5)
        tf_row = ttk.Frame(c4)
        tf_row.grid(row=10, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=5)
        w_add_fld, self.task_add_folder_btn = self._make_fixed_action_btn(
            tf_row, "Add Folder", lambda: self._append_folder_to(self.tf_v, "Add Folder", "task"), px_w=btn_w, px_h=btn_h,
        )
        w_add_fld.pack(side="right", padx=(8, 0))
        self.task_folders_ent = ttk.Entry(tf_row, textvariable=self.tf_v, width=42)
        self.task_folders_ent.pack(side="left", fill="x", expand=True)

        self._build_deployed_capabilities_bar(c4, "task", row=11)

        self.task_cap_selector = TaskCapabilitiesSelector(
            c4,
            on_change=lambda: (not self._loading and self._mark_dirty("task")),
            on_add_request=lambda: self._open_capability_request_dialog("task"),
            app_root=self._app_root,
            list_height=76,
        )
        self.task_cap_selector.grid(row=12, column=0, columnspan=4, sticky="ew", pady=(4, 4))

        foot = ttk.Frame(c4)
        foot.grid(row=13, column=0, columnspan=4, sticky="ew", pady=(8, 0))
        w_send, self.send_to_cline_btn = self._make_fixed_action_btn(foot, "Send to Cline", self._send_active_task_to_cline, px_w=btn_w, px_h=btn_h, accent=True)
        w_send.pack(side="right")
        w_close, self.task_close_reopen_btn = self._make_fixed_action_btn(foot, "Mark Closed", self._toggle_task_closed, px_w=btn_w, px_h=btn_h)
        w_close.pack(side="right", padx=(0, 6))
        w_tchk, self.check_task_btn = self._make_fixed_action_btn(foot, "Check / Test", self._check_test_task, px_w=btn_w, px_h=btn_h)
        w_tchk.pack(side="right", padx=(0, 6))
        w_save, self.verify_task_btn = self._make_fixed_action_btn(foot, "Verify / Save", self._verify_save_task, px_w=btn_w, px_h=btn_h)
        w_save.pack(side="right", padx=(0, 6))
        badge = tk.Label(foot, text="Not Verified", bg=PANE_EN_BG, fg=BRAG_HEX["amber"], font=("Segoe UI", 8, "bold"), anchor="w")
        badge.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self._badge_lbls["task"] = badge
        self.task_action_btn_wraps: list[tk.Frame] = [w_add_fld, w_save, w_tchk, w_close, w_send]
        self.t_type_v.trace_add("write", lambda *_a: self._sync_task_card_header())
        self._refresh_panel_badge("task")
        self._sync_templates_for_context()
        self._sync_task_card_header()

    # --- Sequential Pane Lock & Shading Helpers (i: LLM -> ii: Workspace -> iii: Project -> Task) ---
    @staticmethod
    def _set_subtree_enabled(widget: tk.Misc | None, enabled: bool) -> None:
        if widget is None or not widget.winfo_exists():
            return
        prefix = "EnabledPane" if enabled else "DisabledPane"
        bg_hex = PANE_EN_BG if enabled else PANE_DIS_BG
        if isinstance(widget, ttk.LabelFrame):
            try:
                widget.configure(style=f"{prefix}.TLabelframe")
            except tk.TclError:
                pass
        for ch in widget.winfo_children():
            if isinstance(ch, ttk.Frame):
                try:
                    ch.configure(style=f"{prefix}.TFrame")
                except tk.TclError:
                    pass
            elif isinstance(ch, ttk.Label):
                try:
                    ch.configure(style=f"{prefix}.TLabel")
                except tk.TclError:
                    pass
            elif isinstance(ch, ttk.Checkbutton):
                try:
                    ch.configure(style=f"{prefix}.TCheckbutton")
                except tk.TclError:
                    pass
            elif isinstance(ch, tk.Label) and not getattr(ch, "_keep_bg", False):
                try:
                    ch.configure(bg=bg_hex)
                except tk.TclError:
                    pass
            if isinstance(ch, (ttk.Entry, ttk.Combobox, ttk.Button, ttk.Checkbutton, tk.Entry, tk.Text, tk.Button)):
                if not hasattr(ch, "_enabled_state"):
                    cur_st = str(ch.cget("state"))
                    ch._enabled_state = "readonly" if cur_st == "readonly" else "normal"
                target_st = ch._enabled_state if enabled else "disabled"
                try:
                    if str(ch.cget("state")) != target_st:
                        ch.configure(state=target_st)
                    if isinstance(ch, tk.Text):
                        t_bg = "#ffffff" if enabled else "#e8e8e8"
                        t_fg = PANE_EN_FG if enabled else PANE_DIS_FG
                        if str(ch.cget("bg")) != t_bg or str(ch.cget("fg")) != t_fg:
                            ch.configure(bg=t_bg, fg=t_fg)
                except tk.TclError:
                    pass
            SharedConsoleSetupForm._set_subtree_enabled(ch, enabled)

    def _build_lock_banner(self, parent: tk.Misc, card_key: str) -> tuple[tk.Frame, tk.Label, tk.Button]:
        bar = tk.Frame(parent, bg="#fff8e6", bd=1, relief="solid", padx=8, pady=4)
        bar._keep_bg = True
        lbl = tk.Label(bar, text="", bg="#fff8e6", fg="#7c4a03", font=("Segoe UI", 8, "bold"), anchor="w", justify="left")
        lbl._keep_bg = True
        btn = tk.Button(
            bar, text="Unlock Key Fields",
            command=lambda k=card_key: self._toggle_key_fields_lock(k),
            font=("Segoe UI", 8, "bold"), relief="raised", bd=1, cursor="hand2",
            bg="#e6e6e6", fg="#000000", activebackground="#d6d6d6", activeforeground="#000000", padx=8, pady=1,
        )
        btn._keep_bg = True
        btn.pack(side="right", padx=(8, 0))
        lbl.pack(side="left", fill="x", expand=True)
        return bar, lbl, btn

    def _active_tasks(self) -> list[dict[str, Any]]:
        by_uid = {str(t.get("uid") or ""): t for t in self._tasks}
        out: list[dict[str, Any]] = []
        for t in self._tasks:
            cur: dict[str, Any] | None = t
            seen: set[str] = set()
            is_hid = False
            while cur is not None:
                if cur.get("hidden"):
                    is_hid = True
                    break
                p_iid = str(cur.get("parent_iid") or "")
                if p_iid in by_uid and p_iid not in seen:
                    seen.add(p_iid)
                    cur = by_uid[p_iid]
                else:
                    break
            if not is_hid:
                out.append(t)
        return out

    def has_active_tasks(self) -> bool:
        return bool(self._active_tasks())

    def is_key_fields_locked(self, card_key: str) -> bool:
        return self.has_active_tasks() and not bool(self._key_fields_unlocked.get(card_key, False))

    def _key_widgets_for(self, card_key: str) -> list[tk.Widget]:
        attrs = (
            ("proj_name_ent", "proj_type_cb", "proj_dir_ent", "proj_browse_btn", "ptpl_cb", "proj_ai_desc_ent", "proj_ai_save_chk", "proj_ai_gen_btn")
            if card_key == "project"
            else ("ws_name_ent", "ws_host_ent", "ws_os_cb", "ws_proto_cb", "ws_port_ent", "ws_this_pc_btn", "ws_url_ent")
        )
        return [w for a in attrs if (w := getattr(self, a, None)) is not None and w.winfo_exists()]

    def _toggle_key_fields_lock(self, card_key: str, *, confirm: bool = True) -> bool:
        if not self.has_active_tasks():
            self._key_fields_unlocked[card_key] = False
            self._apply_key_field_locks()
            return False
        if not self._key_fields_unlocked.get(card_key, False):
            if confirm:
                label = "Project" if card_key == "project" else "Workspace"
                ok = messagebox.askyesno(
                    f"Unlock Key {label} Details?",
                    f"This project already has active Task(s).\n\n"
                    f"Changing key {label} details (Name, Type, Folder, Template, Host, or OS) "
                    f"may affect existing task links or templates.\n\n"
                    f"Unlock key {label} fields for intentional editing?",
                    parent=self._app,
                )
                if not ok:
                    return False
            self._key_fields_unlocked[card_key] = True
        else:
            self._key_fields_unlocked[card_key] = False
        self._apply_key_field_locks()
        return True

    def _apply_key_field_locks(self) -> None:
        n_tasks = len(self._active_tasks())
        has_tasks = n_tasks > 0
        if not has_tasks:
            self._key_fields_unlocked["project"] = False
            self._key_fields_unlocked["workspace"] = False
        for card_key, label, bar_attr, lbl_attr, btn_attr in (
            ("project", "Project", "_proj_lock_bar", "_proj_lock_lbl", "proj_unlock_btn"),
            ("workspace", "Workspace", "_ws_lock_bar", "_ws_lock_lbl", "ws_unlock_btn"),
        ):
            bar, lbl, btn = getattr(self, bar_attr, None), getattr(self, lbl_attr, None), getattr(self, btn_attr, None)
            locked = has_tasks and not bool(self._key_fields_unlocked.get(card_key, False))
            if bar is not None and bar.winfo_exists():
                if not has_tasks:
                    bar.grid_remove()
                else:
                    bar.grid()
                    bg, fg = ("#fff8e6", "#7c4a03") if locked else ("#e8eef6", "#0c2d57")
                    s_pl = "s" if n_tasks != 1 else ""
                    msg = (
                        f"Key {label} fields locked ({n_tasks} active task{s_pl}) — click 'Unlock Key Fields' to edit."
                        if locked else f"Key {label} fields unlocked — click 'Verify / Save' to save and re-lock."
                    )
                    bar.configure(bg=bg)
                    if lbl is not None and lbl.winfo_exists():
                        lbl.configure(text=msg, bg=bg, fg=fg)
                    if btn is not None and btn.winfo_exists():
                        btn.configure(text=("Unlock Key Fields" if locked else "Re-Lock"), state="normal")
            for w in self._key_widgets_for(card_key):
                if not hasattr(w, "_enabled_state"):
                    w._enabled_state = "readonly" if str(w.cget("state")) == "readonly" else "normal"
                target_st = "disabled" if locked else w._enabled_state
                try:
                    if str(w.cget("state")) != target_st:
                        w.configure(state=target_st)
                    if isinstance(w, tk.Button):
                        w.configure(
                            bg=("#f4f4f4" if locked else "#e6e6e6"),
                            fg=("#888888" if locked else "#000000"),
                            relief=("flat" if locked else "raised"),
                            cursor=("arrow" if locked else "hand2"),
                        )
                except tk.TclError:
                    pass

    def _sync_panel_locks(self) -> None:
        # Keep all four panels usable and NEVER overwrite an explicit red validation error or green save confirmation!
        self._set_subtree_enabled(getattr(self, "_llm_card", None), True)
        self._set_subtree_enabled(getattr(self, "_ws_card", None), True)
        self._set_subtree_enabled(getattr(self, "_proj_card", None), True)
        self._set_subtree_enabled(getattr(self, "_task_card", None), True)
        self._apply_key_field_locks()
        self._sync_github_button_states()
        self._sync_oi_deploy_btn_state()
        self._sync_ws_add_btn_states()

        for key in ("llm", "workspace", "project", "task"):
            if self._panel_errors.get(key):
                self._set_panel_badge(key, self._panel_errors[key], "red")
            elif self.verified.get(key):
                self._set_panel_badge(key, self._panel_success.get(key) or "Verified & Saved", "green")
            else:
                self._set_panel_badge(key, "Not Verified — click Verify / Save", "amber")

    # --- Project Summary Formatter & Workspace Connections (OS-aware, Local/Remote) ---
    @staticmethod
    def _format_scope_for_display(raw: str) -> str:
        """Convert long single-line comma/semicolon-delimited technical strings into readable lines."""
        txt = str(raw or "").strip()
        if not txt or "\n" in txt or len(txt) <= 110:
            return txt
        lead, rest = ("", txt)
        if ":" in txt and txt.index(":") < 90:
            lead, rest = [x.strip() for x in txt.split(":", 1)]
        parts = [p.strip().rstrip(".") for p in re.split(r"\s*[;,]\s*", rest) if p.strip()]
        if len(parts) < 3:
            return txt
        lines = ([f"{lead}:"] if lead else []) + [f"• {p}" for p in parts]
        return "\n".join(lines)

    def _on_scope_text_key(self, *_a) -> None:
        if self._syncing_scope_txt or not hasattr(self, "proj_scope_txt"):
            return
        self._syncing_scope_txt = True
        try:
            self.p_scope_v.set(self.proj_scope_txt.get("1.0", "end-1c").strip())
        finally:
            self._syncing_scope_txt = False
        self._mark_dirty("project")

    def _on_scope_var_changed(self, *_a) -> None:
        if self._syncing_scope_txt or not hasattr(self, "proj_scope_txt") or not self.proj_scope_txt.winfo_exists():
            return
        self._syncing_scope_txt = True
        try:
            disp = self._format_scope_for_display(self.p_scope_v.get())
            if disp != self.proj_scope_txt.get("1.0", "end-1c").strip():
                self.proj_scope_txt.delete("1.0", "end")
                if disp:
                    self.proj_scope_txt.insert("1.0", disp)
        finally:
            self._syncing_scope_txt = False

    def _is_remote_workspace(self) -> bool:
        return hpb.is_remote_workspace_host(self.wh_v.get(), self.wp_v.get())

    def _on_workspace_host_change(self, *_a) -> None:
        if self._loading or not hasattr(self, "conn_cb"):
            return
        self._refresh_connection_dropdown()

    def _ws_vault_path(self) -> Path | None:
        return getattr(self._app, "_vault_path", None)

    def _sync_workspace_creds_ui(self) -> None:
        """Update the encrypted DPAPI Login Credentials button and badge for Local vs. Remote Workspace."""
        btn = getattr(self, "ws_creds_btn", None)
        lbl = getattr(self, "_ws_creds_lbl", None)
        if btn is None or not btn.winfo_exists():
            return
        remote = self._is_remote_workspace()
        try:
            if not remote:
                btn.configure(state="disabled", bg="#f4f4f4", fg="#888888", relief="flat", cursor="arrow")
                if lbl is not None and lbl.winfo_exists():
                    lbl.configure(text="Local (Not Needed)", fg="#555555")
                return
            btn.configure(state="normal", bg="#e6e6e6", fg="#000000", relief="raised", cursor="hand2")
            proto, port = self._best_deploy_connection()
            cred = bk.get_target_credential(self.wh_v.get().strip(), port, proto, vault_path=self._ws_vault_path())
            if lbl is not None and lbl.winfo_exists():
                if cred.get("has_credential"):
                    mode_lbl = {"password": "DPAPI Encrypted", "ssh_key": "SSH Key", "sso": "Windows SSO"}.get(str(cred.get("auth_mode") or "password"), "DPAPI")
                    u_tag = f" ({cred['user']})" if cred.get("user") else ""
                    lbl.configure(text=f"Saved ({mode_lbl}){u_tag}", fg=BRAG_HEX["green"])
                else:
                    lbl.configure(text="Login Required (Not Set)", fg=BRAG_HEX["amber"])
        except tk.TclError:
            pass

    def save_workspace_credentials(
        self, username: str, password: str = "", *, auth_mode: str = "password", key_path: str = "",
    ) -> dict[str, Any]:
        """Encrypt and save remote Workspace login credentials strictly in per-user Windows DPAPI vault."""
        host = self.wh_v.get().strip()
        proto, port = self._best_deploy_connection()
        res = bk.save_target_credential(
            host, port, proto, username, password,
            auth_mode=auth_mode, key_path=key_path, vault_path=self._ws_vault_path(),
        )
        self._sync_workspace_creds_ui()
        self._set_panel_badge("workspace", f"Login credentials encrypted & saved in Windows DPAPI vault for {host}.", "green")
        return res

    def _open_workspace_credentials_dialog(self) -> None:
        """Modal dialog to save/clear remote Workspace login credentials encrypted via Windows DPAPI."""
        if not self._is_remote_workspace():
            return
        host = self.wh_v.get().strip()
        proto, port = self._best_deploy_connection()
        cur = bk.get_target_credential(host, port, proto, vault_path=self._ws_vault_path())
        dlg = tk.Toplevel(self._app)
        dlg.title(f"Encrypted Login Credentials — {host}")
        dlg.transient(self._app)
        dlg.grab_set()
        dlg.resizable(False, False)
        frm = ttk.Frame(dlg, padding=14)
        frm.pack(fill="both", expand=True)
        frm.columnconfigure(1, weight=1)
        ttk.Label(
            frm,
            text="Credentials are encrypted with Windows DPAPI (your Windows account only)\n"
                 "in Data\\vault.dpapi. Plaintext passwords are NEVER written to Project files, SQLite, or logs.",
            font=("Segoe UI", 8), justify="left",
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))
        mode_map = {"Password (Encrypted DPAPI)": "password", "SSH Private Key File": "ssh_key", "Current Windows Login (SSO)": "sso"}
        rev_map = {v: k for k, v in mode_map.items()}
        mode_v = tk.StringVar(value=rev_map.get(str(cur.get("auth_mode") or "password"), "Password (Encrypted DPAPI)"))
        user_v = tk.StringVar(value=str(cur.get("user") or ""))
        pw_v = tk.StringVar(value="")
        key_v = tk.StringVar(value=str(cur.get("key_path") or ""))
        ttk.Label(frm, text="Login Method:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", pady=4)
        ttk.Combobox(frm, textvariable=mode_v, values=list(mode_map.keys()), state="readonly", width=34).grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=4)
        ttk.Label(frm, text="Username:", font=("Segoe UI", 9, "bold")).grid(row=2, column=0, sticky="w", pady=4)
        ttk.Entry(frm, textvariable=user_v, width=34).grid(row=2, column=1, sticky="ew", padx=(8, 0), pady=4)
        ttk.Label(frm, text="Password:", font=("Segoe UI", 9, "bold")).grid(row=3, column=0, sticky="w", pady=4)
        ttk.Entry(frm, textvariable=pw_v, show="•", width=34).grid(row=3, column=1, sticky="ew", padx=(8, 0), pady=4)
        pw_hint = "(Encrypted password already saved — leave blank to keep existing)" if cur.get("password") else "(Encrypted via Windows DPAPI on save)"
        ttk.Label(frm, text=pw_hint, font=("Segoe UI", 7)).grid(row=4, column=1, sticky="w", padx=(8, 0))
        ttk.Label(frm, text="SSH Key File:", font=("Segoe UI", 9, "bold")).grid(row=5, column=0, sticky="w", pady=4)
        kf = ttk.Frame(frm)
        kf.grid(row=5, column=1, sticky="ew", padx=(8, 0), pady=4)
        ttk.Entry(kf, textvariable=key_v, width=26).pack(side="left", fill="x", expand=True)
        ttk.Button(kf, text="Browse...", command=lambda: key_v.set(filedialog.askopenfilename(parent=dlg, title="Select SSH Private Key") or key_v.get())).pack(side="right", padx=(4, 0))

        def _do_save() -> None:
            am = mode_map.get(mode_v.get(), "password")
            u = user_v.get().strip()
            if am != "sso" and not u:
                messagebox.showwarning("Username Required", "Enter a remote Username before saving.", parent=dlg)
                return
            self.save_workspace_credentials(u, pw_v.get(), auth_mode=am, key_path=key_v.get().strip())
            dlg.destroy()

        def _do_clear() -> None:
            bk.delete_target_credential(host, port, proto, vault_path=self._ws_vault_path())
            self._sync_workspace_creds_ui()
            self._set_panel_badge("workspace", f"Cleared saved DPAPI credentials for {host}.", "amber")
            dlg.destroy()

        btns = ttk.Frame(frm)
        btns.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        ttk.Button(btns, text="Cancel", command=dlg.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(btns, text="Save Encrypted", command=_do_save).pack(side="right")
        if cur.get("has_credential"):
            ttk.Button(btns, text="Clear Saved", command=_do_clear).pack(side="left")

    def detect_workspace_open_interpreter(self, *, refresh: bool = False) -> dict[str, Any]:
        """Detect whether Open Interpreter is already installed on this Workspace (auto-probed locally, cached for remote)."""
        host = self.wh_v.get().strip() or "127.0.0.1"
        ws_os = self.wo_v.get().strip() or self._detect_os()
        remote = self._is_remote_workspace()
        ckey = (host.lower(), ws_os.lower())
        if not hpb.supports_open_interpreter(ws_os):
            return {"ok": False, "installed": False, "supported": False, "summary": f"Not supported on {ws_os}"}
        if not remote:
            if refresh or ckey not in self._oi_probe_cache:
                self._oi_probe_cache[ckey] = bk.probe_oi_workspace(
                    "localhost", os_type=ws_os, protocol="local",
                    app_root=self._app_root, include_version=bool(refresh),
                )
            res = dict(self._oi_probe_cache[ckey])
            res["supported"] = True
            return res
        if refresh:
            proto, port = self._best_deploy_connection()
            self._oi_probe_cache[ckey] = bk.probe_oi_workspace(
                host, os_type=ws_os, protocol=proto, port=port,
                app_root=self._app_root, vault_path=self._ws_vault_path(),
            )
        if ckey in self._oi_probe_cache:
            res = dict(self._oi_probe_cache[ckey])
            res["supported"] = True
            return res
        listed = any("open interpreter" in str(c.get("name") or "").lower() for c in self._connections)
        return {"ok": listed, "installed": listed, "supported": True, "summary": ("Open Interpreter listed in Connections" if listed else "Not checked yet")}

    def _sync_oi_deploy_btn_state(self) -> None:
        """Enable/label Open Interpreter button based on OS support AND live installed detection."""
        self._sync_workspace_creds_ui()
        btn = getattr(self, "ws_deploy_oi_btn", None)
        if btn is None or not btn.winfo_exists():
            return
        ws_os = self.wo_v.get()
        if not hpb.supports_open_interpreter(ws_os):
            try:
                btn.configure(text="Deploy Open Interpreter", state="disabled", bg="#f4f4f4", fg="#888888", relief="flat", cursor="arrow")
            except tk.TclError:
                pass
            return
        oi_info = self.detect_workspace_open_interpreter(refresh=False)
        installed = bool(oi_info.get("installed"))
        if installed and (not self._is_remote_workspace()) and not any("open interpreter" in str(c.get("name") or "").lower() for c in self._connections):
            self._connections.append({
                "name": "Open Interpreter (Local)", "protocol": "open-interpreter", "port": 0,
                "description": str(oi_info.get("summary") or "Already installed locally"),
            })
            self._sync_ws_add_btn_states()
        try:
            if installed:
                btn.configure(text="Open Interpreter (Installed)", state="normal", bg="#dcfce7", fg="#14532d", relief="raised", cursor="hand2")
            else:
                btn.configure(text="Deploy Open Interpreter", state="normal", bg="#dbeafe", fg="#0c2d57", relief="raised", cursor="hand2")
        except tk.TclError:
            pass

    def _refresh_connection_dropdown(self) -> None:
        if not hasattr(self, "conn_cb"):
            return
        labels, mapping = hpb.connection_display_options(self.wo_v.get(), is_remote=self._is_remote_workspace())
        self._conn_map = mapping
        self.conn_cb.configure(values=labels)
        if self.conn_choice_v.get() not in labels and labels:
            self.conn_choice_v.set(labels[0])
        elif not labels:
            self.conn_choice_v.set("")
        self._on_connection_combo_change()
        self._sync_oi_deploy_btn_state()

    def _sync_ws_add_btn_states(self) -> None:
        """Enable 'Add Connection' and 'Add Service' ONLY when the currently selected dropdown item is not yet deployed."""
        def _set_btn(btn: Any, enabled: bool) -> None:
            if btn is None or not btn.winfo_exists():
                return
            try:
                if enabled:
                    btn.configure(state="normal", bg="#e6e6e6", fg="#000000", relief="raised", cursor="hand2")
                else:
                    btn.configure(state="disabled", bg="#f4f4f4", fg="#888888", relief="flat", cursor="arrow")
            except tk.TclError:
                pass

        # 1) Connections: enabled only if current dropdown item (+ port) is NOT already in self._connections
        conn_en = False
        cat_c = self._conn_map.get(self.conn_choice_v.get().strip()) if hasattr(self, "_conn_map") else None
        if cat_c:
            raw_cp = (self.conn_port_v.get() or "").strip()
            try:
                c_port = max(0, min(65535, int(raw_cp))) if raw_cp else int(cat_c.get("port") or 0)
            except ValueError:
                c_port = -1
            c_key = (str(cat_c["name"]).lower(), c_port)
            conn_en = not any((str(c.get("name") or "").lower(), int(c.get("port") or 0)) == c_key for c in (self._connections or []))
        _set_btn(getattr(self, "add_conn_btn", None), conn_en)

        # 2) Services: enabled only if current dropdown item (+ port) is NOT already in self._services
        svc_en = False
        choice_s = self.svc_choice_v.get().strip() if hasattr(self, "svc_choice_v") else ""
        if choice_s == hpb.OTHER_SERVICE_OPTION:
            raw_nm = (self.other_svc_name_v.get() or "").strip()
            if not raw_nm:
                svc_en = True
            else:
                nm_s = raw_nm.split(" - ", 1)[0].strip() if " - " in raw_nm else raw_nm
                try:
                    s_port = max(0, min(65535, int((self.other_svc_port_v.get() or "0").strip() or "0")))
                except ValueError:
                    s_port = -1
                s_key = (nm_s.lower(), s_port)
                svc_en = not any((str(s.get("name") or "").lower(), int(s.get("port") or 0)) == s_key for s in (self._services or []))
        else:
            cat_s = self._svc_map.get(choice_s) if hasattr(self, "_svc_map") else None
            if cat_s:
                raw_sp = (self.svc_port_v.get() or "").strip()
                try:
                    s_port = max(0, min(65535, int(raw_sp))) if raw_sp else int(cat_s.get("port") or 0)
                except ValueError:
                    s_port = -1
                s_key = (str(cat_s["name"]).lower(), s_port)
                svc_en = not any((str(s.get("name") or "").lower(), int(s.get("port") or 0)) == s_key for s in (self._services or []))
        _set_btn(getattr(self, "add_svc_btn", None), svc_en)

    def _on_connection_combo_change(self, *_a) -> None:
        cat = self._conn_map.get(self.conn_choice_v.get()) or {}
        def_p = int(cat.get("port") or 0)
        self.conn_port_v.set(str(def_p) if def_p > 0 else "")
        self._sync_ws_add_btn_states()

    def _add_selected_connection(self) -> None:
        cat = self._conn_map.get(self.conn_choice_v.get().strip())
        if not cat:
            return
        raw_p = (self.conn_port_v.get() or "").strip()
        if raw_p:
            try:
                p_int = max(0, min(65535, int(raw_p)))
            except ValueError:
                self._set_panel_badge("workspace", "Connection Port must be a number (0-65535).", "red")
                return
        else:
            p_int = int(cat.get("port") or 0)
        entry = {"name": cat["name"], "protocol": cat.get("protocol", "local"), "port": p_int, "description": cat.get("description", "")}
        key = (entry["name"].lower(), int(entry["port"]))
        if not any((c["name"].lower(), int(c.get("port") or 0)) == key for c in self._connections):
            self._connections.append(entry)
        self._render_connections_list()
        self._mark_dirty("workspace")
        self.refresh_hierarchy_tree(select_id="workspace")

    def _remove_connection(self, idx: int) -> None:
        if 0 <= idx < len(self._connections):
            self._connections.pop(idx)
            self._render_connections_list()
            self._mark_dirty("workspace")
            self.refresh_hierarchy_tree(select_id="workspace")

    def _render_connections_list(self) -> None:
        if not hasattr(self, "_conn_list_frame") or not self._conn_list_frame.winfo_exists():
            return
        for ch in self._conn_list_frame.winfo_children():
            ch.destroy()
        if not self._connections:
            ttk.Label(self._conn_list_frame, text="No connections added — pick an OS connection above and click Add Connection.", font=("Segoe UI", 8)).pack(anchor="w")
            self.refresh_deployed_capabilities("workspace")
            self._sync_ws_add_btn_states()
            return
        for idx, conn in enumerate(self._connections):
            row = ttk.Frame(self._conn_list_frame)
            row.pack(fill="x", pady=1)
            desc = str(conn.get("description") or "").strip()
            lbl = hpb.format_connection_entry(conn) + (f" — {desc}" if desc else "")
            ttk.Label(row, text=f"• {lbl}", font=("Segoe UI", 8)).pack(side="left", fill="x", expand=True)
            ttk.Button(row, text="Remove", command=lambda i=idx: self._remove_connection(i), width=8).pack(side="right")
        self.refresh_deployed_capabilities("workspace")
        self._sync_ws_add_btn_states()
        if not self._loading:
            self._sync_panel_locks()

    def _best_deploy_connection(self) -> tuple[str, int]:
        """Pick the best command-capable connection (Local, WinRM, or SSH) for Open Interpreter deployment."""
        if not self._is_remote_workspace():
            return "local", 0
        for c in self._connections:
            pr = str(c.get("protocol") or "").strip().lower()
            if pr in ("winrm", "winrm-https", "ssh", "ssh-dpapi", "ssh-key", "powershell"):
                return pr, int(c.get("port") or 0)
        pr0 = self.wp_v.get().strip().lower()
        try:
            pt0 = int((self.wpt_v.get() or "0").strip() or "0")
        except ValueError:
            pt0 = 0
        if pr0 in ("winrm", "winrm-https", "ssh", "ssh-dpapi", "ssh-key", "powershell"):
            return pr0, pt0
        return ("winrm", 5985) if "win" in (self.wo_v.get() or "").strip().lower() else ("ssh-dpapi", 22)

    def deploy_open_interpreter_for_workspace(
        self, *, user: str = "", model: str = "", base_url: str = "",
        repair: bool = False, dry_run: bool = False,
    ) -> dict[str, Any]:
        """Deploy Open Interpreter into the current local or remote Workspace and attach it to Connections on success."""
        host = self.wh_v.get().strip() or "127.0.0.1"
        ws_os = self.wo_v.get().strip() or self._detect_os()
        proto, port = self._best_deploy_connection()
        eff_model = (model or self.mv.get().strip() or "qwen3:32b-q4_K_M").strip()
        eff_url = (base_url or self.uv.get().strip() or "http://127.0.0.1:11434/v1").strip()
        res = bk.deploy_oi_to_workspace(
            host, os_type=ws_os, protocol=proto, port=port, user=user,
            model=eff_model, base_url=eff_url, repair=repair, dry_run=dry_run,
            app_root=self._app_root, vault_path=self._ws_vault_path(),
        )
        self._last_oi_deploy_result = res
        if res.get("ok") and not dry_run:
            self._oi_probe_cache[(host.lower(), ws_os.lower())] = {"ok": True, "installed": True, "summary": res.get("summary", "")}
            cname = "Open Interpreter (Remote Agent)" if self._is_remote_workspace() else "Open Interpreter (Local)"
            if not any("open interpreter" in str(c.get("name") or "").lower() for c in self._connections):
                self._connections.append({"name": cname, "protocol": "open-interpreter", "port": 0, "description": "AI assistant deployed on this Workspace"})
                self._render_connections_list()
                self._mark_dirty("workspace")
                self.refresh_hierarchy_tree(select_id="workspace")
            self._sync_oi_deploy_btn_state()
        self._set_panel_badge("workspace", str(res.get("summary") or "Deploy checked."), ("green" if res.get("ok") else "red"))
        return res

    def _open_deploy_oi_dialog(self) -> None:
        """Dialog to check status, preview plan (dry run), or deploy Open Interpreter into this Workspace."""
        ws_os = self.wo_v.get().strip() or self._detect_os()
        if not hpb.supports_open_interpreter(ws_os):
            self._set_panel_badge(
                "workspace",
                f"Open Interpreter deploy is only supported on Windows 11, macOS, and Linux Servers/Workstations (not '{ws_os}').",
                "amber",
            )
            return
        host = self.wh_v.get().strip() or "127.0.0.1"
        proto, port = self._best_deploy_connection()
        remote = self._is_remote_workspace()
        dlg = tk.Toplevel(self._app)
        dlg.title(f"Open Interpreter — {self.wn_v.get().strip() or host}")
        dlg.transient(self._app)
        dlg.grab_set()
        frm = ttk.Frame(dlg, padding=14)
        frm.pack(fill="both", expand=True)
        frm.columnconfigure(1, weight=1)
        ttk.Label(frm, text="Target Workspace:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", pady=4)
        ttk.Label(frm, text=f"{self.wn_v.get().strip() or host} ({host} | {ws_os} | {proto.upper()}{f':{port}' if port else ''})", font=("Segoe UI", 9)).grid(row=0, column=1, sticky="w", padx=(8, 0), pady=4)
        cred_row = ttk.Frame(frm)
        cred_row.grid(row=1, column=0, columnspan=2, sticky="ew", pady=4)
        cred_lbl = tk.Label(cred_row, text="", bg=PANE_EN_BG, font=("Segoe UI", 8, "bold"), anchor="w")
        cred_lbl.pack(side="left", fill="x", expand=True)
        def _refresh_cred_lbl() -> None:
            if not remote:
                cred_lbl.configure(text="Credentials: Local PC (no remote login needed)", fg="#555555")
            else:
                cr = bk.get_target_credential(host, port, proto, vault_path=self._ws_vault_path())
                if cr.get("has_credential"):
                    cred_lbl.configure(text=f"Credentials: Encrypted DPAPI login saved ({cr.get('user') or 'SSO'})", fg=BRAG_HEX["green"])
                else:
                    cred_lbl.configure(text="Credentials: Not set — click 'Login Credentials...' to save encrypted login", fg=BRAG_HEX["amber"])
        if remote:
            ttk.Button(cred_row, text="Login Credentials...", command=lambda: (self._open_workspace_credentials_dialog(), _refresh_cred_lbl())).pack(side="right")
        _refresh_cred_lbl()
        url_v = tk.StringVar(value=self.uv.get().strip() or "http://192.168.0.16:11434/v1")
        mdl_v = tk.StringVar(value=self.mv.get().strip() or "qwen3:32b-q4_K_M")
        rep_v = tk.BooleanVar(value=False)
        for r_i, (cap, var) in enumerate((("LLM Server URL:", url_v), ("LLM Model:", mdl_v)), start=2):
            ttk.Label(frm, text=cap, font=("Segoe UI", 9, "bold")).grid(row=r_i, column=0, sticky="w", pady=4)
            ttk.Entry(frm, textvariable=var, width=40).grid(row=r_i, column=1, sticky="ew", padx=(8, 0), pady=4)
        ttk.Checkbutton(frm, text="Repair / update existing Open Interpreter configuration", variable=rep_v).grid(row=4, column=1, sticky="w", padx=(8, 0), pady=4)
        out_txt = tk.Text(frm, height=6, width=64, wrap="word", font=("Consolas", 8), bg=UI_CARD_BG, fg="#000000", bd=1, relief="sunken")
        out_txt.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(8, 6))

        def _show(txt: str) -> None:
            if out_txt.winfo_exists():
                out_txt.delete("1.0", "end")
                out_txt.insert("1.0", txt)

        def _run_action(mode: str) -> None:
            if mode == "deploy" and remote:
                if not messagebox.askyesno("Confirm Remote Deployment", f"Deploy/configure Open Interpreter on remote Workspace '{host}' ({ws_os}) via {proto.upper()}?", parent=dlg):
                    return
            _show("Checking..." if mode == "probe" else "Working...")
            def _bg() -> None:
                if mode == "probe":
                    r = self.detect_workspace_open_interpreter(refresh=True)
                    inst_s = "ALREADY INSTALLED" if r.get("installed") else "Not Installed"
                    extra = f"\nBinary: {r.get('binary')}" if r.get("binary") else ""
                    if r.get("llm") and isinstance(r["llm"], dict) and r["llm"].get("model"):
                        extra += f"\nConfigured Model: {r['llm']['model']} ({r['llm'].get('base_url', '')})"
                    msg = f"Status: {inst_s}\n{r.get('summary') or r.get('error') or ''}{extra}"
                    try:
                        self._app.after(0, self._sync_oi_deploy_btn_state)
                    except Exception:
                        pass
                else:
                    r = self.deploy_open_interpreter_for_workspace(model=mdl_v.get().strip(), base_url=url_v.get().strip(), repair=bool(rep_v.get()), dry_run=(mode == "dry"))
                    msg = f"{r.get('summary', '')}\n\n{r.get('stdout', '')}" + (f"\nErrors:\n{r.get('stderr', '')}" if r.get("stderr") else "")
                try:
                    self._app.after(0, lambda m=msg: _show(m))
                except Exception:
                    pass
            threading.Thread(target=_bg, daemon=True).start()

        btns = ttk.Frame(frm)
        btns.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        ttk.Button(btns, text="Close", command=dlg.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(btns, text="Deploy / Configure", command=lambda: _run_action("deploy")).pack(side="right", padx=(6, 0))
        ttk.Button(btns, text="Preview Plan", command=lambda: _run_action("dry")).pack(side="right", padx=(6, 0))
        ttk.Button(btns, text="Check Status", command=lambda: _run_action("probe")).pack(side="left")
        _run_action("probe")

    # --- Workspace Services Dropdown + Other (Name/Description + Port) & Folders ---
    def _set_this_pc(self) -> None:
        if self.is_key_fields_locked("workspace"):
            return
        self.wn_v.set("localhost")
        self.wh_v.set("127.0.0.1")
        self.wo_v.set(self._detect_os())
        self.wp_v.set("local")
        self.wpt_v.set("0")
        self._connections = hpb.default_connections_for_workspace(self.wo_v.get(), is_remote=False)
        self._refresh_connection_dropdown()
        self._render_connections_list()
        self._on_workspace_os_change()

    def _on_workspace_protocol_change(self, *_a) -> None:
        if self.is_key_fields_locked("workspace"):
            return
        proto = self.wp_v.get().strip().lower()
        cur = (self.wpt_v.get() or "").strip()
        defaults = {str(v) for v in bk.PROTOCOL_DEFAULT_PORTS.values()} | {"", "0"}
        # Auto-fill default port only when blank/0 or still at another protocol's default (never overwrite custom ports!)
        if cur in defaults:
            self.wpt_v.set(str(bk.PROTOCOL_DEFAULT_PORTS.get(proto, 0)))
        self._refresh_connection_dropdown()
        self._mark_dirty("workspace")

    def _on_workspace_os_change(self, *_a) -> None:
        if self.is_key_fields_locked("workspace"):
            return
        self._refresh_connection_dropdown()
        self._refresh_service_dropdown()
        self._sync_templates_for_context()
        self._mark_dirty("workspace")

    def get_selected_subcategories(self) -> list[str]:
        if not getattr(self, "_proj_subcat_vars", None):
            return list(getattr(self, "_proj_selected_subcats", []) or [])
        return [name for name, var in self._proj_subcat_vars.items() if bool(var.get())]

    def _sync_build_exe_btn(self) -> None:
        if hasattr(self, "proj_build_exe_btn"):
            on = bool(self.p_standalone_v.get())
            self.proj_build_exe_btn.configure(state=("normal" if on else "disabled"))

    def _on_standalone_toggle(self) -> None:
        self._mark_dirty("project")
        self._sync_build_exe_btn()

    def _trigger_build_standalone_exe(self) -> None:
        if not bool(self.p_standalone_v.get()) or not callable(self._on_build_standalone_exe):
            return
        self._verify_save_project()
        self._on_build_standalone_exe({
            "name": self.pn_v.get().strip(),
            "folder": self.pd_v.get().strip(),
            "project_type": self.pt_v.get().strip(),
        })

    def _render_project_subcategories(self) -> None:
        if not hasattr(self, "_proj_subcats_frame") or not self._proj_subcats_frame.winfo_exists():
            return
        cur_sel = set(self.get_selected_subcategories())
        raw_pt = self.pt_v.get().strip() or "IT Services"
        hi_pt, norm_subs = proj.normalize_project_type_and_subcategories(raw_pt, list(cur_sel))
        cur_sel |= set(norm_subs)
        for ch in list(self._proj_subcats_frame.winfo_children()):
            try:
                ch.destroy()
            except Exception:
                pass
        self._proj_subcat_vars.clear()
        opts = proj.list_subcategories_for_type(hi_pt)
        for idx, name in enumerate(opts):
            v = tk.BooleanVar(value=(name in cur_sel))
            self._proj_subcat_vars[name] = v
            cb = ttk.Checkbutton(
                self._proj_subcats_frame, text=name, variable=v,
                command=lambda: (self._sync_templates_for_context(), self.refresh_deployed_capabilities("project"), self._mark_dirty("project")),
            )
            cb.grid(row=idx // 3, column=idx % 3, sticky="w", padx=(0, 8), pady=1)
        if hasattr(self, "_proj_ide_wrap"):
            try:
                if hi_pt == "Software Application":
                    if not self._proj_ide_wrap.winfo_manager():
                        self._proj_ide_wrap.pack(side="left")
                elif self._proj_ide_wrap.winfo_manager():
                    self._proj_ide_wrap.pack_forget()
            except tk.TclError:
                pass

    def _add_custom_project_type(self, custom_name: str | None = None) -> str:
        """Allow the user to add a new custom high-level Project Type."""
        if custom_name is None:
            from tkinter import simpledialog
            custom_name = simpledialog.askstring(
                "Add Custom Project Type",
                "Enter a new high-level Project Type (e.g. Data & AI, IoT & Automation):",
                parent=self._app,
            ) or ""
        clean = str(custom_name or "").strip()
        if not clean:
            return ""
        self._custom_project_types = bk.add_custom_project_type_db(
            clean, db_path=getattr(self._app, "_db_path", None),
        )
        vals = proj.list_project_types(self._custom_project_types)
        self.proj_type_cb.configure(values=vals)
        self.pt_v.set(clean)
        self._on_project_type_change()
        return clean

    def _run_ai_scope_provisioning(self) -> dict[str, Any]:
        """Run onboarding discovery for Type/Sub-Categories/Scope, write app_profile.json & build Workflow C prompt."""
        import workspace as hcb

        pname = self.pn_v.get().strip() or "Project"
        pdir = self.pd_v.get().strip() or str(self._app_root)
        hi_pt, subs = proj.normalize_project_type_and_subcategories(
            self.pt_v.get().strip() or "IT Services", self.get_selected_subcategories(),
        )
        scope = self.p_scope_v.get().strip()
        is_sa = bool(self.p_standalone_v.get())
        ide = self.p_ide_v.get().strip() if hi_pt == "Software Application" else ""
        profile = hcb.build_app_profile(
            pname, hi_pt, pdir,
            subcategories=subs, scope_description=scope,
            is_standalone_app=is_sa, preferred_ide=ide,
            include_remote_access=(hi_pt in ("IT Services", "WordPress & Websites")),
        )
        if Path(pdir).is_dir():
            try:
                hcb.save_app_profile(pdir, profile)
            except Exception:
                pass
        brief = hcb.build_ai_provisioning_brief(profile)
        res = {"ok": True, "profile": profile, "brief": brief}
        self._last_provisioning_result = res
        self._set_panel_badge(
            "project",
            f"Framework baseline ready ({len(profile['skills'])} skills, {len(profile['tools'])} tools) — AI Provisioning brief prepared.",
            "green",
        )
        if (not getattr(self._app, "_start_hidden", False)) and callable(self._on_send_to_cline):
            self._on_send_to_cline({
                "item_type": "Task",
                "title": f"Provision Project Scope: {pname}",
                "project_name": pname,
                "project_type": hi_pt,
                "project_folder": pdir,
                "description": brief,
                "how_to_check_test": "Confirm all required project-scoped skills, tools, MCPs, and templates are deployed and documented.",
            })
        return res

    def _on_project_type_change(self, *_a) -> None:
        if self.is_key_fields_locked("project"):
            return
        self._render_project_subcategories()
        self._refresh_service_dropdown()
        self._sync_templates_for_context()
        self._mark_dirty("project")
        self._mark_dirty("task")

    def _refresh_service_dropdown(self) -> None:
        labels, mapping = hpb.service_display_options(self._effective_playbook_platform(), self.wo_v.get())
        self._svc_map = mapping
        self.svc_cb.configure(values=labels)
        if self.svc_choice_v.get() not in labels and labels:
            self.svc_choice_v.set(labels[0])
        self._on_service_combo_change()

    def _on_service_combo_change(self, *_a) -> None:
        choice = self.svc_choice_v.get()
        if choice == hpb.OTHER_SERVICE_OPTION:
            self.svc_port_v.set("")
            if not self._other_svc_row.winfo_manager():
                self._other_svc_row.pack(fill="x", pady=(3, 0), before=self._svc_list_frame)
        else:
            if self._other_svc_row.winfo_manager():
                self._other_svc_row.pack_forget()
            cat = self._svc_map.get(choice) or {}
            def_p = int(cat.get("port") or 0)
            self.svc_port_v.set(str(def_p) if def_p > 0 else "")
        self._sync_ws_add_btn_states()

    def _add_selected_service(self) -> None:
        choice = self.svc_choice_v.get().strip()
        if choice == hpb.OTHER_SERVICE_OPTION:
            raw_nm = self.other_svc_name_v.get().strip()
            if not raw_nm:
                self._set_panel_badge("workspace", "Enter a Service Name / Brief Description for Other.", "red")
                return
            try:
                p_int = max(0, min(65535, int((self.other_svc_port_v.get() or "0").strip())))
            except ValueError:
                self._set_panel_badge("workspace", "Service Port must be a number (0-65535).", "red")
                return
            if " - " in raw_nm:
                nm, desc = [x.strip() for x in raw_nm.split(" - ", 1)]
            elif ":" in raw_nm and not raw_nm.lower().startswith("http"):
                nm, desc = [x.strip() for x in raw_nm.split(":", 1)]
            else:
                nm, desc = raw_nm, ""
            entry = {"name": nm, "description": desc, "port": p_int}
            self.other_svc_name_v.set("")
            self.other_svc_port_v.set("0")
        else:
            cat = self._svc_map.get(choice)
            if not cat:
                return
            raw_sp = (self.svc_port_v.get() or "").strip()
            if raw_sp:
                try:
                    p_int = max(0, min(65535, int(raw_sp)))
                except ValueError:
                    self._set_panel_badge("workspace", "Service Port override must be a number (0-65535).", "red")
                    return
            else:
                p_int = int(cat.get("port") or 0)
            entry = {"name": cat["name"], "description": cat.get("description", ""), "port": p_int}
        key = (entry["name"].lower(), int(entry["port"]))
        if not any((s["name"].lower(), int(s.get("port") or 0)) == key for s in self._services):
            self._services.append(entry)
        self._render_services_list()
        self._mark_dirty("workspace")
        self.refresh_hierarchy_tree(select_id="workspace")

    def _remove_service(self, idx: int) -> None:
        if 0 <= idx < len(self._services):
            self._services.pop(idx)
            self._render_services_list()
            self._mark_dirty("workspace")
            self.refresh_hierarchy_tree(select_id="workspace")

    def _render_services_list(self) -> None:
        for ch in self._svc_list_frame.winfo_children():
            ch.destroy()
        if not self._services:
            ttk.Label(self._svc_list_frame, text="No services attached yet — pick a Service above and click Add Service.", font=("Segoe UI", 8)).pack(anchor="w")
            self.refresh_deployed_capabilities("workspace")
            self._sync_ws_add_btn_states()
            return
        for idx, svc in enumerate(self._services):
            row = ttk.Frame(self._svc_list_frame)
            row.pack(fill="x", pady=1)
            ttk.Label(row, text=f"• {hpb.format_service_entry(svc)}", font=("Segoe UI", 8)).pack(side="left", fill="x", expand=True)
            ttk.Button(row, text="Remove", command=lambda i=idx: self._remove_service(i), width=8).pack(side="right")
        self._sync_ws_add_btn_states()
        if not self._loading:
            self._sync_panel_locks()

    def _append_folder_to(self, var: tk.StringVar, title: str, panel_key: str) -> None:
        d = filedialog.askdirectory(parent=self._app, title=title)
        if d:
            cur = [x.strip() for x in var.get().split(";") if x.strip()]
            if d not in cur:
                cur.append(d)
            var.set("; ".join(cur))
            self._mark_dirty(panel_key)
            self.refresh_hierarchy_tree(select_id=panel_key)

    def _pick_project_dir(self) -> None:
        if self.is_key_fields_locked("project"):
            return
        d = filedialog.askdirectory(parent=self._app, title="Select Project Folder", initialdir=self.pd_v.get() or str(self._app_root))
        if d:
            self.pd_v.set(d)
            if not self.pn_v.get().strip():
                self.pn_v.set(Path(d).name)
            self._mark_dirty("project")

    # --- OS-Aware Project & Task Templates + Dynamic Fields ---
    def _effective_playbook_platform(self) -> str:
        raw_pt = self.pt_v.get().strip() or "IT Services"
        if raw_pt == "Software Application":
            subs = self.get_selected_subcategories()
            sub_map = {
                "Python": "Python", "PowerShell": "PowerShell", "PHP": "PHP",
                "C / C++": "C / C++", "C# / VB.NET": "C# / VB.NET",
                "Excel VBA & Office Automation": "Excel VBA",
            }
            for s in subs:
                if s in sub_map:
                    return sub_map[s]
            return "Python"
        return raw_pt

    def _sync_templates_for_context(self) -> None:
        pt = self._effective_playbook_platform()
        wos = self.wo_v.get().strip()
        for kind in ("project", "task"):
            plist = hpb.list_playbooks(platform=pt, entity_type=kind, workspace_os=wos, app_root=self._app_root)
            tmap = {p["title"]: p for p in plist}
            if kind == "project":
                default_tpl = plist[0]["title"] if plist else hpb.AI_GENERATE_OPTION
                names = sorted(tmap.keys(), key=lambda s: s.lower()) + [hpb.AI_GENERATE_OPTION]
                self._proj_tpl_map = tmap
                self.ptpl_cb.configure(values=names)
                if self.ptpl_v.get() not in names or (self.ptpl_v.get() == hpb.AI_GENERATE_OPTION and default_tpl != hpb.AI_GENERATE_OPTION):
                    self.ptpl_v.set(default_tpl if default_tpl in names else names[0])
                self._on_template_selected("project")
            else:
                names = [STANDARD_ITEM_TEMPLATE] + sorted(tmap.keys(), key=lambda s: s.lower()) + [hpb.AI_GENERATE_OPTION]
                self._task_tpl_map = tmap
                self.tpl_cb.configure(values=names)
                if self.tpl_v.get() not in names:
                    self.tpl_v.set(STANDARD_ITEM_TEMPLATE)
                self._on_template_selected("task")
        self.refresh_deployed_capabilities()

    def _on_template_selected(self, kind: str) -> None:
        is_proj = kind == "project"
        choice = self.ptpl_v.get() if is_proj else self.tpl_v.get()
        ai_row = self._proj_ai_row if is_proj else self._task_ai_row
        st_lbl = self._proj_ai_status_lbl if is_proj else self._task_ai_status_lbl
        if choice == hpb.AI_GENERATE_OPTION:
            ai_row.grid(row=(7 if is_proj else 5), column=0, columnspan=4, sticky="ew", pady=(4, 0))
            st_lbl.grid(row=(8 if is_proj else 6), column=0, columnspan=4, sticky="w", pady=(1, 0))
            tpl = self._active_proj_tpl if is_proj else self._active_task_tpl
            self._render_template_fields(kind, tpl if (tpl and tpl.get("is_ai_generated")) else None)
        elif (not is_proj) and choice == STANDARD_ITEM_TEMPLATE:
            ai_row.grid_forget()
            st_lbl.grid_forget()
            self._active_task_tpl = None
            self._render_template_fields("task", None)
        else:
            ai_row.grid_forget()
            st_lbl.grid_forget()
            tpl = (self._proj_tpl_map if is_proj else self._task_tpl_map).get(choice)
            if is_proj:
                self._active_proj_tpl = tpl
            else:
                self._active_task_tpl = tpl
            self._render_template_fields(kind, tpl)
        if not is_proj:
            self._refresh_task_cap_selector()
        if not self._loading:
            self._mark_dirty(kind)

    def _render_template_fields(self, kind: str, tpl: dict[str, Any] | None) -> None:
        is_proj = kind == "project"
        frame = self._proj_fields_frame if is_proj else self._task_fields_frame
        saved = self._proj_saved_values if is_proj else self._task_saved_values
        store = self._proj_field_widgets if is_proj else self._task_field_widgets
        for ch in frame.winfo_children():
            ch.destroy()
        store.clear()
        if not tpl:
            if is_proj or self.tpl_v.get() == hpb.AI_GENERATE_OPTION:
                ttk.Label(
                    frame,
                    text="Describe your requirements above and click 'Generate Template' so AI constructs structured fields.",
                    font=("Segoe UI", 8),
                ).grid(row=0, column=0, columnspan=2, sticky="w", pady=2)
            return

        pt = self._effective_playbook_platform()
        pdir_now = self.pd_v.get().strip()
        row_pad = 8 if is_proj else 5
        fields = list(tpl.get("fields") or [])
        # Spacious 2-column (4-track) grid for single-line/combo fields & full-width rows for multi-line text (both Project & Task!)
        frame.columnconfigure(2, minsize=self._spx(136))
        frame.columnconfigure(3, weight=1)
        compact_fields: list[dict[str, Any]] = []
        text_fields: list[dict[str, Any]] = []
        for f in fields:
            k_f = str(f.get("key") or "")
            fk = str(f.get("kind") or "entry").lower()
            if fk == "text" and k_f not in ("runtime", "test_gate"):
                text_fields.append(f)
            else:
                compact_fields.append(f)
        ordered: list[tuple[dict[str, Any], int, int, int]] = []
        grid_r = 0
        for idx_c, f in enumerate(compact_fields):
            col_pair = (idx_c % 2) * 2
            if idx_c > 0 and col_pair == 0:
                grid_r += 1
            ordered.append((f, grid_r, col_pair, 1))
        if compact_fields:
            grid_r += 1
        for f in text_fields:
            ordered.append((f, grid_r, 0, 3))
            grid_r += 1

        for r_idx, (f, g_row, g_col, g_span) in enumerate(ordered):
            key = str(f.get("key") or f"f{r_idx}")
            cap = str(f.get("caption") or key.title()) + (" *:" if f.get("required") else ":")
            self._mk_wrapped_caption(frame, cap).grid(row=g_row, column=g_col, sticky="nw", pady=row_pad)
            val = saved.get(key) if key in saved else str(f.get("default") or "")
            fkind = str(f.get("kind") or "entry").lower()
            opts = sorted(list(f.get("options") or []), key=lambda s: str(s).lower())
            if key == "runtime":
                fkind = "combo"
                opts = hpb.get_available_runtimes_for_platform(pt, app_root=self._app_root)
            elif key == "test_gate":
                fkind = "combo"
                opts = hpb.get_available_test_commands_for_platform(pt, app_root=self._app_root, project_dir=pdir_now or None)

            val_padx = (8, 18) if (is_proj and g_col == 0 and g_span == 1) else (8, 0)
            if fkind == "combo" and opts:
                if val and val not in opts:
                    opts = sorted(opts + [val], key=lambda s: str(s).lower())
                var = tk.StringVar(value=val if val in opts else opts[0])
                w = ttk.Combobox(frame, textvariable=var, values=opts, state="readonly", width=26 if g_span == 1 else 48)
                w.grid(row=g_row, column=g_col + 1, columnspan=g_span, sticky="ew", padx=val_padx, pady=row_pad)
                var.trace_add("write", lambda *_a, k=kind: self._mark_dirty(k))
                store[key] = (f, var)
            elif fkind == "text":
                t_wrap = ttk.Frame(frame)
                expand_row = is_proj and key == "objective"
                t_wrap.grid(row=g_row, column=g_col + 1, columnspan=g_span, sticky=("nsew" if expand_row else "ew"), padx=val_padx, pady=row_pad)
                if expand_row:
                    frame.rowconfigure(g_row, weight=1)
                t_wrap.columnconfigure(0, weight=1)
                t_wrap.rowconfigure(0, weight=1)
                h_lines = 5 if expand_row else 3
                w = tk.Text(
                    t_wrap, height=h_lines, wrap="word", font=("Segoe UI", 9),
                    bg=UI_CARD_BG, fg="#000000", bd=1, relief="sunken",
                )
                tsb = ttk.Scrollbar(t_wrap, orient="vertical", command=w.yview)
                w.configure(yscrollcommand=tsb.set)
                w.grid(row=0, column=0, sticky="nsew")
                tsb.grid(row=0, column=1, sticky="ns")
                if val:
                    w.insert("1.0", val)
                w.bind("<KeyRelease>", lambda _e, k=kind: self._mark_dirty(k))
                store[key] = (f, w)
            else:
                var = tk.StringVar(value=val)
                w = ttk.Entry(frame, textvariable=var, width=26 if g_span == 1 else 48)
                w.grid(row=g_row, column=g_col + 1, columnspan=g_span, sticky="ew", padx=val_padx, pady=row_pad)
                var.trace_add("write", lambda *_a, k=kind: self._mark_dirty(k))
                store[key] = (f, var)
        if not self._loading:
            self._sync_panel_locks()

    def get_template_values(self, kind: str) -> dict[str, str]:
        store = self._proj_field_widgets if kind == "project" else self._task_field_widgets
        out: dict[str, str] = {}
        for key, (_f, w) in store.items():
            if isinstance(w, tk.StringVar):
                out[key] = w.get().strip()
            elif isinstance(w, tk.Text):
                out[key] = w.get("1.0", "end-1c").strip()
        return out

    def set_template_field_value(self, kind: str, key: str, value: str) -> None:
        store = self._proj_field_widgets if kind == "project" else self._task_field_widgets
        if key not in store:
            return
        _f, w = store[key]
        if isinstance(w, tk.StringVar):
            w.set(value)
        elif isinstance(w, tk.Text):
            w.delete("1.0", "end")
            w.insert("1.0", value)
        self._mark_dirty(kind)

    def _run_ai_template(self, kind: str, *, synchronous: bool = False) -> dict[str, Any] | None:
        is_proj = kind == "project"
        desc = (self.proj_ai_desc_v if is_proj else self.task_ai_desc_v).get().strip()
        st_var = self.proj_ai_status_v if is_proj else self.task_ai_status_v
        btn = self.proj_ai_gen_btn if is_proj else self.task_ai_gen_btn
        save_flag = bool((self.proj_ai_save_v if is_proj else self.task_ai_save_v).get())
        llm_cfg = {"provider": self.pv.get().strip() or "openai", "base_url": self.uv.get().strip(), "model": self.mv.get().strip()}
        api_key = self.kv.get().strip()
        pt = self._effective_playbook_platform()
        wos = self.wo_v.get().strip() or self._detect_os()
        svcs = list(self._services)

        st_var.set("Generating structured template via verified LLM...")
        btn.configure(state="disabled")

        def _apply(res: dict[str, Any]) -> None:
            if not self.winfo_exists():
                return
            btn.configure(state="normal")
            tpl = res["template"]
            if save_flag:
                try:
                    tpl = hpb.save_custom_template(tpl, app_root=self._app_root)
                except Exception:
                    pass
            if is_proj:
                self._active_proj_tpl = tpl
                self._proj_tpl_map[tpl["title"]] = tpl
            else:
                self._active_task_tpl = tpl
                self._task_tpl_map[tpl["title"]] = tpl
            self._render_template_fields(kind, tpl)
            st_var.set(res.get("message", "Template ready."))
            self._mark_dirty(kind)

        def _work() -> dict[str, Any]:
            return hpb.generate_ai_template(
                llm_cfg=llm_cfg, api_key=api_key, entity_type=kind,
                project_type=pt, workspace_os=wos, services=svcs, user_description=desc,
            )

        if synchronous:
            res = _work()
            _apply(res)
            return res

        def _bg() -> None:
            res = _work()
            try:
                self._app.after(0, lambda r=res: _apply(r))
            except Exception:
                pass

        threading.Thread(target=_bg, daemon=True).start()
        return None

    # --- LLM Model Auto-Refresh ---
    def _refresh_models_now(self) -> None:
        self._fetch_gen += 1
        my_gen = self._fetch_gen
        p_val, u_val, k_val = self.pv.get().strip(), self.uv.get().strip(), self.kv.get().strip()
        self.mst_v.set("Fetching available models...")

        def _bg() -> None:
            _ok, mdls, msg = self._fetch_models(p_val, u_val, k_val, timeout=4.0)

            def _apply() -> None:
                if my_gen != self._fetch_gen or not self.winfo_exists():
                    return
                if mdls:
                    self.llm_model_cb.configure(values=mdls)
                    cur_m = self.mv.get().strip()
                    if not cur_m or cur_m not in mdls:
                        prev_l = self._loading
                        self._loading = True
                        try:
                            self.mv.set(mdls[0])
                        finally:
                            self._loading = prev_l
                self.mst_v.set(msg)
                if _ok and mdls and self.mv.get().strip() in mdls and not self.verified.get("llm"):
                    if callable(getattr(self._app, "_on_live_llm_detected", None)):
                        self._app._on_live_llm_detected(self.pv.get().strip(), self.uv.get().strip(), self.mv.get().strip())

            try:
                self._app.after(0, _apply)
            except Exception:
                pass

        threading.Thread(target=_bg, daemon=True).start()

    def _schedule_refresh(self, *_a) -> None:
        if self._debounce_id:
            try:
                self._app.after_cancel(self._debounce_id)
            except Exception:
                pass
        self._debounce_id = self._app.after(450, self._refresh_models_now)

    def _pick_best_local(self) -> None:
        best = self._pick_best(self._app_root)
        if best:
            self.pv.set("openai")
            self.uv.set(best["base_url"])
            self.mv.set(best["model"])
            self.mst_v.set(best["reason"])
        else:
            self.mst_v.set("No .gguf models found in .\\LocalLLM\\models.")

    # --- Per-Object Verification, Save & Gate ---
    def _set_panel_badge(self, key: str, text: str, color: str) -> None:
        lbl = self._badge_lbls.get(key)
        if lbl is not None and lbl.winfo_exists():
            lbl.configure(text=text, fg=BRAG_HEX.get(color, "#000000"))

    def _refresh_panel_badge(self, key: str) -> None:
        if self.verified.get(key):
            self._set_panel_badge(key, "Verified & Saved", "green")
        else:
            self._set_panel_badge(key, "Not Verified — click Verify / Save", "amber")

    def _mark_dirty(self, key: str) -> None:
        if self._loading:
            return
        self._panel_errors.pop(key, None)
        self._panel_success.pop(key, None)
        if self.verified.get(key):
            self.verified[key] = False
        self._refresh_panel_badge(key)
        self._update_gate_state()

    def _split_folders(self, raw: str) -> list[str]:
        out: list[str] = []
        for x in (raw or "").split(";"):
            p = x.strip()
            if p and p not in out:
                out.append(p)
        return out

    def _validate_template_fields(self, kind: str) -> tuple[bool, str, dict[str, str]]:
        tpl = self._active_proj_tpl if kind == "project" else self._active_task_tpl
        vals = self.get_template_values(kind)
        missing: list[str] = []
        if tpl:
            for f in (tpl.get("fields") or []):
                if f.get("required") and not vals.get(str(f.get("key") or "")):
                    missing.append(str(f.get("caption") or f.get("key")))
        if missing:
            return False, f"Missing required template field(s): {', '.join(missing)}", vals
        return True, "", vals

    def _report_panel_validation(self, key: str, ok: bool, msg: str) -> bool:
        """Persist and display unmistakable red validation error or green save confirmation."""
        if ok:
            self._panel_errors.pop(key, None)
            self._panel_success[key] = msg or "Verified & Saved"
            self.verified[key] = True
            self._set_panel_badge(key, self._panel_success[key], "green")
        else:
            self._panel_success.pop(key, None)
            self._panel_errors[key] = msg or "Validation failed — check required fields marked *."
            self.verified[key] = False
            self._set_panel_badge(key, self._panel_errors[key], "red")
        if hasattr(self._app, "help_var"):
            try:
                self._app.help_var.set(self._panel_success.get(key) if ok else self._panel_errors.get(key, ""))
            except Exception:
                pass
        self._update_gate_state()
        return bool(ok)

    def _verify_save_llm(self) -> bool:
        prov = self.pv.get().strip().lower() or "openai"
        url = self.uv.get().strip()
        mdl = self.mv.get().strip()
        key = self.kv.get().strip()
        if not mdl:
            return self._report_panel_validation("llm", False, "Cannot save — LLM Model is required.")
        if prov == "gemini" and not key:
            return self._report_panel_validation("llm", False, "Cannot save — Gemini API Key is required.")
        if prov != "gemini" and not url:
            return self._report_panel_validation("llm", False, "Cannot save — Base URL is required.")

        llm_data = {"provider": prov, "base_url": url, "model": mdl}
        try:
            if self._on_verify_llm is not None:
                ok, msg = self._on_verify_llm(llm_data, key)
            else:
                ok_p, mdls, pmsg = self._fetch_models(prov, url, key, timeout=3.5)
                if not ok_p:
                    ok, msg = False, pmsg
                elif mdls and mdl not in mdls:
                    ok, msg = False, f"Model '{mdl}' not reported by server ({len(mdls)} available)."
                else:
                    ok, msg = True, f"Verified & Saved ({prov} / {mdl})"
        except Exception as ex:
            ok, msg = False, f"LLM verification failed: {ex}"
        res = self._report_panel_validation("llm", bool(ok), msg)
        if res and self._selected_node_id == "llm":
            self.select_node("project" if self.verified.get("workspace") else "workspace")
        return res

    def _check_test_workspace(self) -> dict[str, Any]:
        """Embedded Check / Test for Workspace: can the application connect/access this Workspace (honoring custom port)?"""
        try:
            p_int = max(0, min(65535, int((self.wpt_v.get() or "0").strip())))
        except ValueError:
            res = {"ok": False, "kind": "workspace", "summary": "[FAIL] Invalid Port: must be 0-65535.", "details": []}
            self._last_check_result = res
            self._set_panel_badge("workspace", res["summary"], "red")
            return res
        ws_data = {
            "name": self.wn_v.get().strip() or "localhost",
            "host": self.wh_v.get().strip() or "127.0.0.1",
            "os_type": self.wo_v.get().strip() or self._detect_os(),
            "protocol": self.wp_v.get().strip() or "local",
            "port": p_int,
            "url": self.wu_v.get().strip(),
            "connections": list(self._connections),
            "services": list(self._services),
            "folders": self._split_folders(self.wf_v.get()),
        }
        res = bk.check_test_workspace(ws_data)
        if res.get("ok") and hpb.supports_open_interpreter(ws_data["os_type"]):
            remote = self._is_remote_workspace()
            proto_d, port_d = self._best_deploy_connection()
            if (not remote) or bk.has_target_credential(ws_data["host"], port_d, proto_d, vault_path=self._ws_vault_path()):
                oi_r = self.detect_workspace_open_interpreter(refresh=True)
                res["open_interpreter"] = oi_r
                res.setdefault("details", []).append(oi_r.get("summary") or "")
                self._sync_oi_deploy_btn_state()
        self._last_check_result = res
        self._set_panel_badge("workspace", res["summary"], ("green" if res["ok"] else "red"))
        return res

    def _check_test_project_folders(self) -> dict[str, Any]:
        """Embedded Check / Test for Project & Attached Folders: can the application access (read/write) the folder(s)?"""
        meta = self._node_meta.get(self._selected_node_id) or {}
        if meta.get("kind") == "folder" and str(meta.get("path") or "").strip():
            res = bk.check_test_folder(str(meta["path"]))
            self._last_check_result = res
            self._set_panel_badge("project", res["summary"], ("green" if res["ok"] else "red"))
            return res
        pdir = self.pd_v.get().strip()
        extra = self._split_folders(self.pf_extra_v.get())
        folders = ([pdir] if pdir else []) + [f for f in extra if f != pdir]
        if not folders:
            res = {"ok": False, "kind": "folder", "checks": [], "summary": "[FAIL] Project Folder is blank."}
            self._last_check_result = res
            self._set_panel_badge("project", res["summary"], "red")
            return res
        checks = [bk.check_test_folder(f) for f in folders]
        ok_all = all(c["ok"] for c in checks)
        if ok_all:
            summary = checks[0]["summary"] if len(checks) == 1 else f"[PASS] All {len(checks)} folder(s) accessible (read/write OK)"
        else:
            first_bad = next(c for c in checks if not c["ok"])
            summary = first_bad["summary"]
        res = {"ok": ok_all, "kind": "folder", "checks": checks, "summary": summary}
        self._last_check_result = res
        self._set_panel_badge("project", summary, ("green" if ok_all else "red"))
        return res

    def _check_test_task(self) -> dict[str, Any]:
        """Embedded Check / Test for Task: uses explicit 'How to Check / Test' input or implicit wording in the Task."""
        payload = self._collect_task_form_payload()
        try:
            ws_port = max(0, min(65535, int((self.wpt_v.get() or "0").strip())))
        except ValueError:
            ws_port = 0
        ws_data = {
            "name": self.wn_v.get().strip() or "localhost",
            "host": self.wh_v.get().strip() or "127.0.0.1",
            "os_type": self.wo_v.get().strip() or self._detect_os(),
            "protocol": self.wp_v.get().strip() or "local",
            "port": ws_port,
            "url": self.wu_v.get().strip(),
            "folders": self._split_folders(self.wf_v.get()),
        }
        res = bk.check_test_task(payload, project_dir=payload.get("project_folder") or "", workspace=ws_data)
        self._last_check_result = res
        self._set_panel_badge("task", res["summary"], ("green" if res["ok"] else "red"))
        if res["ok"] and (not getattr(self._app, "_start_hidden", False)) and callable(self._on_send_to_cline):
            chk_payload = dict(payload)
            chk_payload["title"] = f"Check / Test: {payload.get('title') or 'Task'}"
            chk_payload["description"] = res["prompt"]
            self._on_send_to_cline(chk_payload)
        return res

    def _verify_save_workspace(self) -> bool:
        nm = self.wn_v.get().strip()
        host = self.wh_v.get().strip()
        os_t = self.wo_v.get().strip() or self._detect_os()
        missing: list[str] = []
        if not nm:
            missing.append("Workspace Name")
        if not host:
            missing.append("Host / IP")
        if missing:
            return self._report_panel_validation("workspace", False, f"Cannot save — missing required field(s): {', '.join(missing)}.")
        try:
            p_int = max(0, min(65535, int((self.wpt_v.get() or "0").strip())))
        except ValueError:
            return self._report_panel_validation("workspace", False, "Invalid Port: must be a whole number between 0 and 65535.")
        ws_data = {
            "name": nm, "host": host, "os_type": os_t, "protocol": self.wp_v.get().strip() or "local",
            "port": p_int, "url": self.wu_v.get().strip(),
            "connections": list(self._connections),
            "services": list(self._services),
            "folders": self._split_folders(self.wf_v.get()),
        }
        try:
            if self._on_verify_workspace is not None:
                ok, msg = self._on_verify_workspace(ws_data)
            else:
                ok, msg = True, f"Verified & Saved ({nm} / {os_t})"
        except Exception as ex:
            ok, msg = False, f"Workspace save failed: {ex}"
        if ok and self.has_active_tasks():
            self._key_fields_unlocked["workspace"] = False
        return self._report_panel_validation("workspace", bool(ok), msg)

    def _verify_save_project(self) -> bool:
        pname = self.pn_v.get().strip()
        pdir = self.pd_v.get().strip()
        raw_ptype = self.pt_v.get().strip() or "IT Services"
        hi_ptype, subs = proj.normalize_project_type_and_subcategories(raw_ptype, self.get_selected_subcategories())
        ptype = raw_ptype if raw_ptype in proj.PLATFORM_TEMPLATE_DIRS else hi_ptype
        self._proj_selected_subcats = list(subs)
        problems: list[str] = []
        if not pname:
            problems.append("Project Name")
        if not pdir:
            problems.append("Project Folder")
        ok_f, err_f, vals = self._validate_template_fields("project")
        if problems:
            extra = f" ({err_f})" if (not ok_f and err_f) else ""
            return self._report_panel_validation(
                "project", False, f"Cannot save — missing required field(s): {', '.join(problems)}{extra}.",
            )
        if not ok_f:
            return self._report_panel_validation("project", False, f"Cannot save — {err_f}.")
        self._proj_saved_values = dict(vals)
        extra_f = self._split_folders(self.pf_extra_v.get())
        tpl = self._active_proj_tpl
        proj_data = {
            "name": pname, "project_type": hi_ptype, "raw_project_type": ptype,
            "subcategories": list(subs),
            "scope_description": self.p_scope_v.get().strip(),
            "is_standalone_app": bool(self.p_standalone_v.get()),
            "preferred_ide": (self.p_ide_v.get().strip() if hi_ptype == "Software Application" else ""),
            "folder": pdir, "extra_folders": extra_f,
            "github_repo_url": self.pg_url_v.get().strip(),
            "github_local_dir": self.pg_dir_v.get().strip(),
            "template_id": str((tpl or {}).get("id") or ""),
            "template_title": str((tpl or {}).get("title") or self.ptpl_v.get().strip()),
            "template": tpl, "fields": vals,
            "workspace": {
                "name": self.wn_v.get().strip(), "host": self.wh_v.get().strip(),
                "os_type": self.wo_v.get().strip(), "services": list(self._services),
            },
        }
        try:
            if self._on_verify_project is not None:
                ok, msg = self._on_verify_project(proj_data)
            else:
                proj.create_project(pdir, ptype, project_name=pname)
                ok, msg = True, f"Verified & Saved ({pname} / {ptype})"
        except Exception as ex:
            ok, msg = False, f"Project save failed: {ex}"
        if ok and self.has_active_tasks():
            self._key_fields_unlocked["project"] = False
        return self._report_panel_validation("project", bool(ok), msg)

    def _collect_task_form_payload(self) -> dict[str, Any]:
        """Collect all current unified Task / Error / Enhancement form values into a clean dict."""
        vals = self.get_template_values("task")
        desc = self.task_desc_txt.get("1.0", "end-1c").strip() if hasattr(self, "task_desc_txt") else ""
        notes = self.task_notes_txt.get("1.0", "end-1c").strip() if hasattr(self, "task_notes_txt") else ""
        tpl = self._active_task_tpl
        pctx = dict(self._task_parent_ctx or {"kind": "project", "iid": "project", "label": self.pn_v.get().strip() or "Project"})
        existing = next((t for t in self._tasks if self._active_task_uid and t.get("uid") == self._active_task_uid), None)
        item_type = self.t_type_v.get().strip() or "Task"
        if item_type not in WORK_ITEM_TYPES:
            item_type = "Task"
        return {
            "uid": self._active_task_uid,
            "db_id": existing.get("db_id") if existing else None,
            "enh_id": existing.get("enh_id") if existing else None,
            "task_dir": str(existing.get("task_dir") or "") if existing else "",
            "item_type": item_type,
            "priority": self.t_prio_v.get().strip() or "Medium",
            "status": self.t_status_v.get().strip() or "Open",
            "schedule_type": ("scheduled" if self.t_sched_type_v.get().strip().lower() == "scheduled" else "one_off"),
            "schedule_cadence": (self.t_sched_cad_v.get().strip() if self.t_sched_type_v.get().strip().lower() == "scheduled" else ""),
            "schedule_time": (self.t_sched_time_v.get().strip() if self.t_sched_type_v.get().strip().lower() == "scheduled" else ""),
            "app_area": self.t_area_v.get().strip(),
            "ui_element": self.t_elem_v.get().strip(),
            "title": self.tt_v.get().strip(),
            "description": desc,
            "check_test": notes,
            "how_to_check_test": notes,
            "comments": notes,
            "project_name": self.pn_v.get().strip() or (Path(self.pd_v.get().strip()).name if self.pd_v.get().strip() else ""),
            "project_type": self.pt_v.get().strip() or "IT Services",
            "project_folder": self.pd_v.get().strip(),
            "workspace_name": self.wn_v.get().strip() or "localhost",
            "parent_kind": pctx.get("kind", "project"),
            "parent_iid": pctx.get("iid", "project"),
            "parent_label": f"{str(pctx.get('kind') or 'project').title()} '{pctx.get('label') or 'Project'}'",
            "parent_task_id": pctx.get("db_id") if pctx.get("kind") == "task" else None,
            "template_id": str((tpl or {}).get("id") or ""),
            "template_title": str((tpl or {}).get("title") or ("" if self.tpl_v.get().strip() == STANDARD_ITEM_TEMPLATE else self.tpl_v.get().strip())),
            "template": tpl,
            "fields": vals,
            "selected_skills": (self.task_cap_selector.get_selected_skills() if hasattr(self, "task_cap_selector") else []),
            "selected_tools": (self.task_cap_selector.get_selected_tools() if hasattr(self, "task_cap_selector") else []),
            "folders": self._split_folders(self.tf_v.get()),
            "workspace": {
                "name": self.wn_v.get().strip(), "host": self.wh_v.get().strip(),
                "os_type": self.wo_v.get().strip(), "services": list(self._services),
            },
        }

    def _toggle_task_closed(self) -> bool:
        """Mark the current Task / Error / Enhancement Closed (auto-stamping Closed date) or Reopen it."""
        cur_st = self.t_status_v.get().strip() or "Open"
        self.t_status_v.set("Open" if cur_st in ("Closed", "Completed") else "Closed")
        self._sync_task_card_header()
        return self._verify_save_task()

    def _send_active_task_to_cline(self) -> dict[str, Any] | None:
        """Save, export (.md + .json), enable Plan mode, switch to Cline view, and start processing automatically."""
        if not self._verify_save_task():
            return None
        payload = self._collect_task_form_payload()
        existing = next((t for t in self._tasks if self._active_task_uid and t.get("uid") == self._active_task_uid), None)
        if existing:
            payload["task_dir"] = str(existing.get("task_dir") or payload.get("task_dir") or "")
            payload["created_date"] = str(existing.get("created_date") or "")
            payload["actual_date"] = str(existing.get("actual_date") or "")
        if callable(self._on_send_to_cline):
            res = self._on_send_to_cline(payload)
        else:
            pdir = payload.get("project_folder") or str(self._app_root)
            out_dir = Path(payload["task_dir"]) if payload.get("task_dir") else (Path(pdir) / "Tasks")
            res = bk.export_work_item_for_cline(out_dir, payload)
        self._last_sent_export = res
        return res

    def _verify_save_task(self) -> bool:
        task_data = self._collect_task_form_payload()
        _pdt, title = bk.split_task_date_prefix(task_data["title"])
        task_data["title"] = title
        if _pdt and not str(task_data.get("created_date") or "").strip():
            task_data["created_date"] = _pdt
        if title != self.tt_v.get().strip():
            self.tt_v.set(title)
        pdir = task_data["project_folder"]
        item_type = task_data["item_type"]
        problems: list[str] = []
        if not title:
            problems.append("Title / Summary")
        if not pdir:
            problems.append("Project Folder (save Project Details first)")
        ok_f, err_f, vals = self._validate_template_fields("task")
        if problems:
            extra = f" ({err_f})" if (not ok_f and err_f) else ""
            return self._report_panel_validation(
                "task", False, f"Cannot save — missing required field(s): {', '.join(problems)}{extra}.",
            )
        if not ok_f:
            return self._report_panel_validation("task", False, f"Cannot save — {err_f}.")
        self._task_saved_values = dict(vals)
        self.tg_v.set(task_data["description"] or vals.get("objective") or vals.get("symptom") or vals.get("packages") or next(iter(vals.values()), ""))
        self.ta_v.set(vals.get("acceptance") or "")
        saved_meta: dict[str, Any] = {}
        try:
            if self._on_verify_task is not None:
                ret = self._on_verify_task(task_data)
                if isinstance(ret, tuple) and len(ret) >= 2:
                    ok, msg = bool(ret[0]), str(ret[1])
                    if len(ret) >= 3 and isinstance(ret[2], dict):
                        saved_meta = dict(ret[2])
                else:
                    ok, msg = bool(ret), f"Verified & Saved {item_type} '{title}'"
            else:
                ok, msg = True, f"Verified & Saved {item_type} '{title}'"
        except Exception as ex:
            ok, msg = False, f"Save failed: {ex}"
        if ok:
            today_s = _dt.date.today().isoformat()
            c_dt = str(saved_meta.get("created_date") or saved_meta.get("created_at") or today_s)
            cl_dt = str(saved_meta.get("actual_date") or saved_meta.get("closed_at") or (today_s if task_data["status"] in ("Closed", "Completed") else ""))
            self.t_dates_v.set(f"Created: {c_dt[:16]}  |  Closed: {cl_dt[:16] or '—'}")
            target_uid = self._active_task_uid
            existing = next((t for t in self._tasks if target_uid and t.get("uid") == target_uid), None)
            rec_update = {
                "title": title,
                "item_type": item_type,
                "priority": task_data["priority"],
                "status": task_data["status"],
                "schedule_type": task_data["schedule_type"],
                "schedule_cadence": task_data["schedule_cadence"],
                "schedule_time": task_data["schedule_time"],
                "app_area": task_data["app_area"],
                "ui_element": task_data["ui_element"],
                "description": task_data["description"],
                "comments": task_data["comments"],
                "created_date": c_dt,
                "actual_date": cl_dt,
                "template_title": task_data["template_title"],
                "folders": list(task_data["folders"]),
                "fields": dict(vals),
                "hidden": False,
            }
            if saved_meta.get("id") is not None:
                rec_update["db_id"] = saved_meta["id"]
            if saved_meta.get("enh_id") is not None:
                rec_update["enh_id"] = saved_meta["enh_id"]
            if saved_meta.get("task_dir"):
                rec_update["task_dir"] = str(saved_meta["task_dir"])
            if existing is not None:
                existing.update(rec_update)
            else:
                target_uid = f"task_{len(self._tasks)}_{int(_dt.datetime.now().timestamp())}"
                new_rec = {
                    "uid": target_uid,
                    "db_id": saved_meta.get("id"),
                    "enh_id": saved_meta.get("enh_id"),
                    "parent_kind": task_data["parent_kind"],
                    "parent_iid": task_data["parent_iid"],
                    "parent_task_id": task_data["parent_task_id"],
                    **rec_update,
                }
                self._tasks.append(new_rec)
                self._active_task_uid = target_uid
            self._creating_new_task = False
            self._selected_node_id = target_uid
            self._sync_task_card_header()
        return self._report_panel_validation("task", bool(ok), msg)

    def collect_missing(self) -> list[str]:
        labels = (("llm", "LLM Server/Model"), ("workspace", "Workspace"), ("project", "Project"), ("task", "Task"))
        return [lbl for k, lbl in labels if not self.verified.get(k)]

    def can_open_cline(self) -> bool:
        """Open in Cline is always available whenever at least one LLM is online."""
        if self._is_llm_online_fn is not None:
            try:
                return bool(self._is_llm_online_fn())
            except Exception:
                pass
        return bool(self.verified.get("llm"))

    def _update_gate_state(self) -> None:
        self._sync_panel_locks()
        if not self._loading:
            self.refresh_hierarchy_tree(select_id=self._selected_node_id)
        miss = self.collect_missing()
        ready = len(miss) == 0
        can_open = self.can_open_cline()
        if self.launch_cline_btn is not None:
            try:
                if self.launch_cline_btn.winfo_exists():
                    if hasattr(self._app, "_set_btn_state"):
                        self._app._set_btn_state(
                            self.launch_cline_btn, "normal" if can_open else "disabled",
                            tip=(
                                "Open in Embedded Cline Console."
                                if can_open else "Disabled: at least one LLM must be online to open in Cline."
                            ),
                        )
                    elif hasattr(self._app, "_set_inline_btn"):
                        self._app._set_inline_btn(self.launch_cline_btn, state=("normal" if can_open else "disabled"))
                    else:
                        self.launch_cline_btn.configure(state=("normal" if can_open else "disabled"))
            except tk.TclError:
                pass
        if self._on_gate_change is not None:
            try:
                self._on_gate_change(ready, miss)
            except Exception:
                pass

    def _open_cline_clicked(self) -> None:
        if not self.can_open_cline():
            self._update_gate_state()
            return
        self._on_open_cline()
