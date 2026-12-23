"""Native Pure-Python Dark Chat UI Control (CustomTkinter) for AI Primer Agent.

Modern, rounded dark chat widget (`NativeChatUIFrame`) embedded directly inside Tkinter:
zero Microsoft Edge, zero subprocesses, instant 0ms toggle with Embedded Cline UI,
live token streaming, collapsible Thinking, code blocks with Copy, `/clear` & `/exit`.
"""

from __future__ import annotations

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

import hub_backend as bk

BG_CANVAS, BG_SURFACE, BG_USER_CARD, BG_CODE = "#0d1117", "#161b22", "#132033", "#090d13"
BG_BTN_SEC, BG_BTN_SEC_H = "#21262d", "#30363d"
BG_BTN_PRI, BG_BTN_PRI_H = "#1f6feb", "#388bfd"
BG_BTN_STOP, BG_BTN_STOP_H = "#b91c1c", "#dc2626"
BG_BTN_DIS, BORDER_DIS, FG_BTN_DIS = "#30363d", "#484f58", "#8b949e"
BORDER_SUBTLE, BORDER_USER = "#30363d", "#1f3a5f"
FG_PRIMARY, FG_WHITE, FG_MUTED = "#e6edf3", "#ffffff", "#8b949e"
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
        self._default_hint: str = "Enter: new line  \u00b7  Click Send \u27a4 to submit  \u00b7  /clear  \u00b7  /exit"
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
        # Enter naturally inserts a newline for multi-line prompts; clicking 'Send ➤' is the ONLY way to send!
        self.hint_lbl = ctk.CTkLabel(
            self.composer_outer, text=self._default_hint,
            text_color=FG_MUTED, font=("Segoe UI", self._fs(11)), anchor="w",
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
        """Enter always inserts a newline; clicking the Send button is the only way to submit."""
        return None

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
                self.hint_lbl.configure(text=self._default_hint, text_color=FG_MUTED)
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
                    text_color=FG_MUTED,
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


class ClineComposerBar(ctk.CTkFrame):
    """VS-Code/Cline-style dark multi-line composer (Enter=newline, click ➤ Send=only way to submit, 📎=attach files)."""

    def __init__(
        self,
        parent: tk.Widget,
        *,
        on_send: Callable[[str, list[str]], bool] | None = None,
        on_status: Callable[[str], None] | None = None,
        initial_dir_provider: Callable[[], str] | None = None,
        on_layout_change: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent, fg_color=BG_SURFACE, corner_radius=0, border_width=1, border_color=BORDER_SUBTLE)
        self._on_send = on_send or (lambda _t, _f: False)
        self._on_status = on_status or (lambda _m: None)
        self._initial_dir_provider = initial_dir_provider or (lambda: "")
        self._on_layout_change = on_layout_change or (lambda: None)
        self.attached_files: list[str] = []
        self._llm_ready: bool = True
        self._llm_wait_badge: str = ""
        self._llm_wait_hint: str = ""
        self._default_hint: str = "Enter: new line / list  \u00b7  Click \u27a4 (Send) to submit  \u00b7  \U0001f4ce: attach files"
        try:
            self._dpi_scale: float = max(1.0, float(self.winfo_fpixels("1i")) / 96.0)
        except Exception:
            self._dpi_scale = 1.0
        self._build_ui()

    def _fs(self, px_at_96: int) -> int:
        return max(11, int(round(px_at_96 * self._dpi_scale)))

    def _sz(self, px_at_96: int) -> int:
        return max(1, int(round(px_at_96 * self._dpi_scale)))

    def _build_ui(self) -> None:
        self.chips_row = ctk.CTkFrame(self, fg_color="transparent", corner_radius=0)
        self.box = ctk.CTkFrame(self, fg_color=BG_CANVAS, corner_radius=10, border_width=1, border_color=BORDER_SUBTLE)
        self.box.pack(fill="x", padx=10, pady=(7, 3))
        self.attach_btn = ctk.CTkButton(
            self.box, text="\U0001f4ce", width=self._sz(36), height=self._sz(34), corner_radius=8,
            fg_color=BG_BTN_SEC, hover_color=BG_BTN_SEC_H, text_color=FG_ACCENT,
            border_width=1, border_color=BORDER_SUBTLE, font=("Segoe UI Emoji", self._fs(14)), command=self.pick_files,
        )
        self.attach_btn.pack(side="left", anchor="s", padx=(8, 4), pady=8)
        ctk.CTkLabel(self.box, text="\u276f", text_color=FG_ACCENT, font=("Consolas", self._fs(16), "bold")).pack(side="left", anchor="n", padx=(2, 2), pady=10)
        self.send_btn = ctk.CTkButton(
            self.box, text="Send \u27a4", width=self._sz(96), height=self._sz(34), corner_radius=8,
            fg_color=BG_BTN_PRI, hover_color=BG_BTN_PRI_H, text_color=FG_WHITE,
            font=("Segoe UI", self._fs(13), "bold"), command=self.submit,
        )
        self.send_btn.pack(side="right", anchor="s", padx=(4, 8), pady=8)
        self.input_box = ctk.CTkTextbox(
            self.box, height=self._sz(62), fg_color=BG_CANVAS, text_color=FG_PRIMARY,
            border_width=0, corner_radius=6, font=("Segoe UI", self._fs(15)), wrap="word",
        )
        self.input_box.pack(side="left", fill="both", expand=True, padx=(4, 4), pady=6)
        self.input_box._textbox.configure(insertbackground=FG_ACCENT, selectbackground="#264f78")
        # Enter ALWAYS inserts a newline for multi-line prompts; clicking 'Send ➤' is the ONLY way to submit!
        self.input_box._textbox.bind("<Return>", self._on_return_key)
        self.input_box._textbox.bind("<KP_Enter>", self._on_return_key)
        self.hint_lbl = ctk.CTkLabel(
            self, text=self._default_hint,
            text_color=FG_MUTED, font=("Segoe UI", self._fs(11)), anchor="w",
        )
        self.hint_lbl.pack(fill="x", padx=14, pady=(0, 5))

    def _on_return_key(self, event: tk.Event | None = None) -> str:
        """Always insert a newline on Enter (never submit; clicking 'Send ➤' is the only way to send)."""
        try:
            self.input_box._textbox.insert("insert", "\n")
            self.input_box._textbox.see("insert")
        except tk.TclError:
            pass
        return "break"

    def attach_files(self, paths: list[str] | tuple[str, ...]) -> list[str]:
        for raw in (paths or ()):
            s = str(raw or "").strip()
            if s and s not in self.attached_files:
                self.attached_files.append(s)
        self._render_chips()
        return list(self.attached_files)

    def remove_attached_file(self, path: str) -> None:
        self.attached_files = [p for p in self.attached_files if p != path]
        self._render_chips()

    def clear_attachments(self) -> None:
        self.attached_files.clear()
        self._render_chips()

    def _render_chips(self) -> None:
        for ch in list(self.chips_row.winfo_children()):
            try:
                ch.destroy()
            except Exception:
                pass
        if not self.attached_files:
            if self.chips_row.winfo_manager():
                self.chips_row.pack_forget()
            self._on_layout_change()
            return
        if not self.chips_row.winfo_manager():
            self.chips_row.pack(fill="x", padx=10, pady=(6, 0), before=self.box)
        for fp in self.attached_files:
            chip = ctk.CTkFrame(self.chips_row, fg_color=BG_USER_CARD, corner_radius=8, border_width=1, border_color=BORDER_USER)
            chip.pack(side="left", padx=(0, 6), pady=2)
            ctk.CTkLabel(chip, text=(Path(fp).name or fp)[:32], text_color=FG_ACCENT, font=("Consolas", self._fs(12), "bold")).pack(side="left", padx=(8, 2), pady=2)
            ctk.CTkButton(
                chip, text="\u00d7", width=self._sz(20), height=self._sz(20), corner_radius=6,
                fg_color="transparent", hover_color=BG_BTN_SEC_H, text_color=FG_MUTED,
                font=("Segoe UI", self._fs(12), "bold"), command=lambda p=fp: self.remove_attached_file(p),
            ).pack(side="left", padx=(0, 4), pady=2)
        self._on_layout_change()

    def pick_files(self) -> list[str]:
        from tkinter import filedialog
        init_dir = ""
        try:
            init_dir = str(self._initial_dir_provider() or "").strip()
        except Exception:
            init_dir = ""
        picked = filedialog.askopenfilenames(
            parent=self.winfo_toplevel(), title="Attach File(s) to Cline Prompt",
            initialdir=(init_dir if (init_dir and Path(init_dir).is_dir()) else None),
        )
        if picked:
            self.attach_files(list(picked))
            self._on_status(f"Attached {len(self.attached_files)} file(s) to Cline prompt.")
        return list(self.attached_files)

    def set_llm_ready(self, ready: bool, *, badge: str = "", hint: str = "") -> None:
        """Enable blue Send when LLM is ready; mute & disable Send while server/model/context are not ready."""
        self._llm_ready = bool(ready)
        self._llm_wait_badge = (badge or "").strip()
        self._llm_wait_hint = (hint or "").strip()
        try:
            if self._llm_ready:
                self.send_btn.configure(
                    state="normal", text="Send \u27a4", width=self._sz(96),
                    fg_color=BG_BTN_PRI, hover_color=BG_BTN_PRI_H, text_color=FG_WHITE,
                    border_width=0,
                )
                self.hint_lbl.configure(text=self._default_hint, text_color=FG_MUTED)
            else:
                self.send_btn.configure(
                    state="disabled", text="Send \u27a4", width=self._sz(96),
                    fg_color=BG_BTN_DIS, hover_color=BG_BTN_DIS,
                    text_color=FG_BTN_DIS, text_color_disabled=FG_BTN_DIS,
                    border_width=1, border_color=BORDER_DIS,
                )
                self.hint_lbl.configure(
                    text=(self._llm_wait_hint or "Draft & attach files freely — Send unlocks automatically once the LLM is Ready."),
                    text_color=FG_MUTED,
                )
        except tk.TclError:
            pass

    def submit(self) -> bool:
        if not self._llm_ready:
            self._on_status(self._llm_wait_hint or "LLM is still loading — Send will unlock once Ready.")
            return False
        try:
            raw = self.input_box.get("1.0", "end")
        except tk.TclError:
            return False
        prompt = (raw or "").rstrip("\r\n")
        files = list(self.attached_files)
        if not prompt.strip() and not files:
            return False
        ok = bool(self._on_send(prompt, files))
        if ok:
            try:
                self.input_box.delete("1.0", "end")
            except tk.TclError:
                pass
            self.clear_attachments()
        return ok

    def focus_input(self) -> None:
        try:
            top = self.winfo_toplevel()
            if top.winfo_viewable():
                top.focus_force()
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
