"""HTTP/1.1 Keep-Alive & Chunked SSE Transport Contract Tests for Cline (AutoRouter) & Chat UI.

Fast contract suite guarding against SocketIO timeout poisoning, duplicate HTTP/1.1 headers on
mid-stream errors, Windows BufferedReader close stalls on cancel, Win32 ctypes collisions,
and Child app_profile.json stripping leaks.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

BIN_DIR = Path(__file__).resolve().parent
if str(BIN_DIR) not in sys.path:
    sys.path.insert(0, str(BIN_DIR))

import llm as ar  # noqa: E402
import workspace as bk  # noqa: E402
import workspace as hcb  # noqa: E402
import cline as ecl  # noqa: E402
import storage as hp  # noqa: E402
import llm as pllm  # noqa: E402


def _write_chunked(handler: BaseHTTPRequestHandler, data: bytes, *, finish: bool = True) -> None:
    if data:
        handler.wfile.write(f"{len(data):x}\r\n".encode("ascii") + data + b"\r\n")
    if finish:
        handler.wfile.write(b"0\r\n\r\n")
    handler.wfile.flush()


def _make_sse_chunk(model: str, *, content: str = "", reasoning: str = "", finish: str | None = None) -> bytes:
    delta: dict[str, Any] = {}
    if reasoning:
        delta["reasoning_content"] = reasoning
    if content:
        delta["content"] = content
    obj = {
        "id": "cmpl-http11", "object": "chat.completion.chunk", "created": int(time.time()),
        "model": model, "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    return f"data: {json.dumps(obj, ensure_ascii=False)}\n\n".encode("utf-8")


def _start_http11_mock(
    *, model_id: str = "m-http11", post_header_delay: float = 0.0,
    reasoning_text: str = "", reply_text: str = "HTTP11_OK",
    fail_status: int = 0, abort_mid_stream: bool = False,
) -> tuple[ThreadingHTTPServer, int]:
    class _HTTP11Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def log_message(self, *_a: Any) -> None: return
        def do_GET(self) -> None:
            raw = json.dumps({"data": [{"id": model_id, "status": {"value": "loaded"}}]}).encode("utf-8")
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
        def do_POST(self) -> None:
            n = int(self.headers.get("Content-Length") or "0")
            _ = self.rfile.read(n) if n > 0 else b""
            if fail_status >= 400:
                raw = json.dumps({"error": {"message": f"Mock HTTP {fail_status}"}}).encode("utf-8")
                self.send_response(fail_status); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
                return
            self.send_response(200); self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked"); self.end_headers(); self.wfile.flush()
            if post_header_delay > 0:
                time.sleep(post_header_delay)
            if abort_mid_stream:
                self.close_connection = True
                try:
                    self.connection.shutdown(socket.SHUT_RDWR)
                except Exception:
                    pass
                return
            try:
                if reasoning_text:
                    _write_chunked(self, _make_sse_chunk(model_id, reasoning=reasoning_text), finish=False)
                _write_chunked(self, _make_sse_chunk(model_id, content=reply_text, finish="stop") + b"data: [DONE]\n\n")
            except OSError:
                pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _HTTP11Handler)
    threading.Thread(target=srv.serve_forever, daemon=True, name="test-http11-mock").start()
    return srv, int(srv.server_address[1])


def test_cline_http11_post_header_pause_and_keepalives() -> str:
    srv, port = _start_http11_mock(model_id="m-pause", post_header_delay=0.65, reply_text="POST_HEADER_PAUSE_OK")
    errs: list[str] = []
    try:
        slots = [{"slot": 1, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "model": "m-pause", "context_window": 32768, "enabled": 1}]
        rtr = ar.AutoRouterServer(
            slots_provider=lambda: slots, states_provider=lambda: {1: ("green", "Ready")},
            on_exchange=lambda r: errs.append(str(r.get("error_body") or "")), sse_keepalive_sec=0.2,
        )
        rtr.start()
        try:
            req = urllib.request.Request(
                f"{rtr.base_url}/chat/completions",
                data=json.dumps({"model": "auto-router", "stream": True, "messages": [{"role": "user", "content": "hi"}]}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                txt = resp.read().decode("utf-8", errors="replace")
            assert txt.count(": keepalive") >= 2 and "POST_HEADER_PAUSE_OK" in txt and "data: [DONE]" in txt, txt[:300]
            assert "HTTP/1.1" not in txt and not any(errs), (errs, txt[:300])
        finally:
            rtr.stop()
    finally:
        srv.shutdown(); srv.server_close()
    return "Cline HTTP/1.1 chunked SSE post-header pause + keepalives OK"


def test_cline_http11_midstream_abort_no_duplicate_headers() -> str:
    srv, port = _start_http11_mock(model_id="m-drop", post_header_delay=0.1, abort_mid_stream=True)
    try:
        slots = [{"slot": 1, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "model": "m-drop", "context_window": 32768, "enabled": 1}]
        rtr = ar.AutoRouterServer(
            slots_provider=lambda: slots, states_provider=lambda: {1: ("green", "Ready")},
            sse_keepalive_sec=0.2, upstream_timeout=3.0,
        )
        rtr.start()
        try:
            req = urllib.request.Request(
                f"{rtr.base_url}/chat/completions",
                data=json.dumps({"model": "auto-router", "stream": True, "messages": [{"role": "user", "content": "hi"}]}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                txt = resp.read().decode("utf-8", errors="replace")
            assert "HTTP/1.1" not in txt, f"Duplicate HTTP headers leaked into SSE body: {txt[:250]!r}"
        finally:
            rtr.stop()
    finally:
        srv.shutdown(); srv.server_close()
    return "Cline HTTP/1.1 mid-stream abort emits zero duplicate headers"


def test_cline_http11_failover_slot1_to_slot2() -> str:
    s1, p1 = _start_http11_mock(model_id="m1", fail_status=500)
    s2, p2 = _start_http11_mock(model_id="m2", post_header_delay=0.35, reply_text="FAILOVER_HTTP11_OK")
    try:
        slots = [
            {"slot": 1, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{p1}/v1", "model": "m1", "context_window": 32768, "enabled": 1},
            {"slot": 2, "name": "LAN", "tier": "LAN", "provider": "openai", "base_url": f"http://127.0.0.1:{p2}/v1", "model": "m2", "context_window": 65536, "enabled": 1},
        ]
        rtr = ar.AutoRouterServer(
            slots_provider=lambda: slots, states_provider=lambda: {1: ("green", "Ready"), 2: ("green", "Ready")},
            sse_keepalive_sec=0.15,
        )
        rtr.start()
        try:
            req = urllib.request.Request(
                f"{rtr.base_url}/chat/completions",
                data=json.dumps({"model": "auto-router", "stream": True, "messages": [{"role": "user", "content": "hi"}]}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                txt = resp.read().decode("utf-8", errors="replace")
            assert "FAILOVER_HTTP11_OK" in txt and "HTTP/1.1" not in txt, txt[:300]
            assert rtr.last_route.get("slot") == 2 and rtr.last_route.get("failed_over") is True, rtr.last_route
        finally:
            rtr.stop()
    finally:
        s1.shutdown(); s1.server_close()
        s2.shutdown(); s2.server_close()
    return "Cline HTTP/1.1 Slot 1 (HTTP 500) -> Slot 2 chunked SSE failover OK"


def test_chat_http11_post_header_pause_and_fast_cancel() -> str:
    srv, port = _start_http11_mock(
        model_id="chat-http11", post_header_delay=1.7, reasoning_text="thinking...", reply_text="CHAT_HTTP11_OK",
    )
    try:
        slot = {"slot": 2, "name": "SlowHTTP11", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "model": "chat-http11"}
        chunks: list[tuple[str, bool]] = []
        ok, rep, _ = bk.stream_simple_chat_turn(
            slot, [{"role": "user", "content": "hi"}], timeout=10.0, show_thinking=True,
            on_chunk=lambda tok, is_th: chunks.append((tok, is_th)),
        )
        assert ok is True and "CHAT_HTTP11_OK" in rep, (ok, rep)
        assert ("thinking...", True) in chunks and ("CHAT_HTTP11_OK", False) in chunks, chunks

        cev = threading.Event()
        threading.Timer(0.25, cev.set).start()
        t0 = time.monotonic()
        ok_c, rep_c, _ = bk.stream_simple_chat_turn(slot, [{"role": "user", "content": "hi"}], timeout=10.0, cancel_event=cev)
        elapsed = time.monotonic() - t0
        assert ok_c is False and "Cancelled" in rep_c and elapsed < 1.0, (ok_c, rep_c, elapsed)
    finally:
        srv.shutdown(); srv.server_close()
    return "Chat HTTP/1.1 >1.5s pause + <1s cancel abort OK"


def test_win32_toolhelp_ctypes_and_child_profile_gate() -> str:
    if sys.platform == "win32":
        assert isinstance(pllm._win32_find_pids_by_exe(Path(sys.executable)), list)
        assert isinstance(ecl._find_descendant_pids(os.getpid()), list)
    with tempfile.TemporaryDirectory(prefix="child_prof_gate_") as td:
        troot = Path(td)
        managed = hcb.build_app_profile("MainApp", "Software Application", troot, is_standalone_app=False)
        hcb.save_app_profile(troot, managed)
        orig_app, orig_bun = hp.get_app_root, hp.get_bundle_root
        try:
            hp.get_app_root = lambda: troot  # type: ignore[assignment]
            hp.get_bundle_root = lambda: troot  # type: ignore[assignment]
            assert hcb.get_active_app_profile() is None, "Managed (non-standalone) app_profile.json must NOT strip Main App!"
            standalone = hcb.build_app_profile("ChildApp", "IT Services", troot, is_standalone_app=True)
            hcb.save_app_profile(troot, standalone)
            got = hcb.get_active_app_profile()
            assert got is not None and got.get("app_name") == "ChildApp", got
        finally:
            hp.get_app_root = orig_app  # type: ignore[assignment]
            hp.get_bundle_root = orig_bun  # type: ignore[assignment]
    # Hardware-adaptive LocalLLM ctx-size & hybrid load-mode auto-tuning (low-end, hybrid, high-VRAM)
    assert pllm.compute_local_ctx_limits({"ram_total_gb": 8.0, "vram_total_gb": 2.0}, model_size_gb=4.0) == (16384, 32768)
    assert pllm.compute_local_ctx_limits({"ram_total_gb": 32.0, "vram_total_gb": 16.0}, model_size_gb=22.0) == (32768, 98304)
    assert pllm.compute_local_ctx_limits({"ram_total_gb": 32.0, "vram_total_gb": 24.0}, model_size_gb=8.0) == (65536, 131072)
    assert pllm.resolve_effective_load_mode({"vram_free_gb": 15.0}, model_size_gb=22.0, user_load_mode="auto") == "none"
    assert pllm.resolve_effective_load_mode({"vram_free_gb": 15.0}, model_size_gb=8.0, user_load_mode="auto") == "mmap"
    assert pllm.resolve_effective_load_mode({"vram_free_gb": 15.0}, model_size_gb=8.0, user_load_mode="none") == "none"
    # Verify supplement_project_connectors preserves app_profile.json skills (e.g. bash-scripting on Windows)
    import cline as hsk
    with tempfile.TemporaryDirectory(prefix="prof_skills_keep_") as td_sk:
        p_sk = Path(td_sk)
        (p_sk / "app_profile.json").write_text(json.dumps({"skills": ["bash-scripting"]}), encoding="utf-8")
        res_sk = hsk.supplement_project_connectors(p_sk, ["Python"], enable_mcps=False)
        assert "bash-scripting" in (res_sk.get("synced_skills") or []) and (p_sk / ".cline" / "skills" / "bash-scripting" / "SKILL.md").is_file(), res_sk
    return "Win32 ctypes isolation, Child profile gate, hardware-adaptive LocalLLM & profile-skills sync OK"


def run_live_llm_smoke() -> str:
    slots = bk.load_llm_slots_db()
    online_slot = None
    for s in slots:
        if not s.get("enabled", 1) or not (s.get("model") or "").strip():
            continue
        col, _st = bk.probe_llm_slot(s, timeout=2.5)
        if col == "green":
            online_slot = s
            break
    if online_slot is None:
        return "SKIPPED (no online LLM server currently listening)"
    ok_chat, txt_chat, _ = bk.stream_simple_chat_turn(
        online_slot, [{"role": "user", "content": "Reply with exactly: LIVE_OK"}],
        max_tokens=32, timeout=45.0, show_thinking=False,
    )
    assert ok_chat is True and bool(txt_chat.strip()), (ok_chat, txt_chat)
    rtr = ar.AutoRouterServer(
        slots_provider=lambda: [online_slot], states_provider=lambda: {int(online_slot["slot"]): ("green", "Ready")},
        sse_keepalive_sec=2.0,
    )
    rtr.start()
    try:
        req = urllib.request.Request(
            f"{rtr.base_url}/chat/completions",
            data=json.dumps({"model": "auto-router", "stream": True, "max_tokens": 32, "messages": [{"role": "user", "content": "Reply with exactly: LIVE_OK"}]}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=45.0) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        assert "data:" in raw and "HTTP/1.1" not in raw, raw[:200]
    finally:
        rtr.stop()
    return f"Live LLM Cline + Chat streaming verified against slot {online_slot['slot']} ({online_slot['model']})"


def test_proactive_context_archiving_and_pruning() -> str:
    import llm as rg

    # 1) Deduplicate superseded file reads without breaking assistant/tool pairing
    dup_msgs = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "inspect app"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "read_files", "arguments": json.dumps({"files": [{"path": "C:\\app\\dev_hub.py", "start_line": 1, "end_line": 100}]})}}]},
        {"role": "tool", "tool_call_id": "c1", "content": "OLD_READ_BODY " + ("x" * 600)},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "c2", "type": "function", "function": {"name": "read_files", "arguments": json.dumps({"files": [{"path": "C:\\app\\dev_hub.py", "start_line": 1, "end_line": 100}]})}}]},
        {"role": "tool", "tool_call_id": "c2", "content": "NEW_READ_BODY " + ("y" * 600)},
    ] + [
        {"role": "tool", "tool_call_id": f"tail_{i}", "content": f"recent {i}"}
        for i in range(4)
    ]
    assert rg.deduplicate_superseded_tool_reads(dup_msgs) == 1
    assert "superseded" in str(dup_msgs[3]["content"]).lower() and "NEW_READ_BODY" in str(dup_msgs[5]["content"])

    # 2) Cold-resume proactive archiving -> secret-redacted file on disk + warm anchor reuse + Plan->Act flip archive
    with tempfile.TemporaryDirectory(prefix="ctx_arch_") as td:
        arch_dir = Path(td) / "History"
        slot = {"slot": 1, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": "http://127.0.0.1:11438/v1", "model": "qwen4", "context_window": 32768, "enabled": 1}
        rtr = ar.AutoRouterServer(
            slots_provider=lambda: [slot],
            states_provider=lambda: {1: ("green", "Ready")},
            archive_dir_provider=lambda: arch_dir,
        )
        msgs: list[dict[str, Any]] = [
            {"role": "system", "content": "You are Cline in Plan mode."},
            {"role": "user", "content": "<user_input mode='plan'>Audit project</user_input>"},
        ]
        for i in range(14):
            msgs.append({"role": "assistant", "content": f"Implementation Plan Step {i}: inspected module_{i}.py", "tool_calls": [{"id": f"t_{i}", "type": "function", "function": {"name": "editor", "arguments": json.dumps({"path": f"bin/mod_{i}.py"})}}]})
            msgs.append({"role": "tool", "tool_call_id": f"t_{i}", "content": f"Bearer tok_super_secret_{i}_abcdef123456 " + ("code line\n" * 600)})
        msgs.append({"role": "user", "content": "Continue"})
        big_body = {"model": "qwen4", "messages": msgs}
        before_tok = ar.estimate_payload_tokens(big_body)
        assert before_tok > 25000, before_tok

        # Turn 1 (cold resume): proactively archives & compacts
        out1, c1 = rtr._maybe_proactive_compact_for_slot(big_body, slot, is_cloud_slot=False)
        assert c1.get("compacted") and not c1.get("reused_anchor"), c1
        assert c1["after_tokens"] < before_tok * 0.6, (before_tok, c1["after_tokens"])
        arch_p1 = Path(str(c1.get("archive_path") or ""))
        assert arch_p1.is_file(), c1
        arch_txt = arch_p1.read_text(encoding="utf-8")
        assert "tok_super_secret_" not in arch_txt, "Secret leaked into context archive!"
        msg_blob1 = "\n".join(str(m.get("content") or "") for m in out1["messages"])
        assert str(arch_p1) in msg_blob1, "Archive path missing from folded digest!"

        # Turn 2 (warm follow-up): reuses locked KV-cache compaction anchor
        msgs2 = list(msgs) + [{"role": "assistant", "content": "Done step"}, {"role": "user", "content": "Next?"}]
        _out2, c2 = rtr._maybe_proactive_compact_for_slot({"model": "qwen4", "messages": msgs2}, slot, is_cloud_slot=False)
        assert c2.get("reused_anchor") is True, c2

        # Turn 3 (Plan -> Act mode switch): archives cleanly while preserving ACT MODE
        msgs3 = list(msgs2) + [{"role": "user", "content": "<mode_notice>The user switched from plan mode to act mode before sending this message.</mode_notice>\nYes"}]
        out3, c3 = rtr._maybe_proactive_compact_for_slot({"model": "qwen4", "messages": msgs3}, slot, is_cloud_slot=False)
        assert c3.get("compacted") and not c3.get("reused_anchor"), c3
        assert "mode_notice" in json.dumps(out3["messages"]) or "ACT MODE" in json.dumps(out3["messages"])
    return "Superseded read dedup, cold-resume/mode-switch archiving (redacted) & warm KV anchor reuse OK"


def test_zero_switch_popup_after_pre_routing_archive_and_failure_logging() -> str:
    srv, port = _start_http11_mock(model_id="qwen4-local", reply_text="LOCAL_STAYED_OK")
    switch_prompts: list[dict[str, Any]] = []
    exchanges: list[dict[str, Any]] = []
    try:
        with tempfile.TemporaryDirectory(prefix="pre_route_arch_") as td:
            arch_dir = Path(td) / "History"
            slots = [
                {"slot": 1, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "model": "qwen4-local", "context_window": 32768, "enabled": 1},
                {"slot": 3, "name": "Cloud Gemini", "tier": "Cloud", "provider": "gemini", "base_url": "", "model": "gemini-4", "context_window": 1000000, "enabled": 1},
            ]
            rtr = ar.AutoRouterServer(
                slots_provider=lambda: slots,
                states_provider=lambda: {1: ("green", "Ready"), 3: ("green", "Ready")},
                on_confirm_switch=lambda req: (switch_prompts.append(dict(req)), False)[1],
                is_auto_select_provider=lambda: True,
                on_exchange=lambda rec: exchanges.append(dict(rec)),
                archive_dir_provider=lambda: arch_dir,
            )
            rtr.start()
            try:
                msgs: list[dict[str, Any]] = [
                    {"role": "system", "content": "You are Cline."},
                    {"role": "user", "content": "Review latest code"},
                ]
                for i in range(18):
                    msgs.append({"role": "assistant", "content": f"Checked file_{i}.py", "tool_calls": [{"id": f"c_{i}", "type": "function", "function": {"name": "read_files", "arguments": json.dumps({"files": [{"path": f"bin/f_{i}.py"}]})}}]})
                    msgs.append({"role": "tool", "tool_call_id": f"c_{i}", "content": ("line of code\n" * 600)})
                msgs.append({"role": "user", "content": "Summarize changes"})
                assert ar.estimate_payload_tokens({"messages": msgs}) > 40000

                # Turn 1 + Turn 2: >40k history with 32k LocalLLM + 1M Cloud online MUST compact/archive BEFORE routing -> ZERO switch popups!
                for turn_extra in ([], [{"role": "assistant", "content": "LOCAL_STAYED_OK"}, {"role": "user", "content": "Next check"}]):
                    req = urllib.request.Request(
                        f"{rtr.base_url}/chat/completions",
                        data=json.dumps({"model": "auto-router", "stream": True, "messages": msgs + turn_extra}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                    )
                    with urllib.request.urlopen(req, timeout=5.0) as resp:
                        body_txt = resp.read().decode("utf-8", errors="replace")
                    assert "LOCAL_STAYED_OK" in body_txt, body_txt[:200]
                assert len(switch_prompts) == 0, f"Unexpected switch prompt(s) fired despite proactive archive: {switch_prompts}"
                assert rtr.last_route.get("slot") == 1, rtr.last_route
                assert list(arch_dir.glob("context_archive_*.md")), "Expected archive file under History/"
            finally:
                rtr.stop()

            # Verify no-online-LLM / overflow failures ALWAYS emit an ok=False exchange record for logging
            fail_ex: list[dict[str, Any]] = []
            rtr_off = ar.AutoRouterServer(
                slots_provider=lambda: slots,
                states_provider=lambda: {1: ("red", "Offline"), 3: ("red", "Offline")},
                on_exchange=lambda rec: fail_ex.append(dict(rec)),
            )
            rtr_off.start()
            try:
                req_off = urllib.request.Request(
                    f"{rtr_off.base_url}/chat/completions",
                    data=json.dumps({"model": "auto-router", "stream": False, "messages": [{"role": "user", "content": "hi"}]}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req_off, timeout=5.0) as _r:
                    _ = _r.read()
                assert any((not x.get("ok")) and x.get("error_body") for x in fail_ex), fail_ex
            finally:
                rtr_off.stop()
    finally:
        srv.shutdown(); srv.server_close()
    return "Pre-routing Local archive (0 switch popups) + guaranteed failure logging OK"


def test_switch_prompt_never_nags_twice_and_actionable_options() -> str:
    import llm as rg

    # 1) Non-mandatory switch declined ONCE -> remembered for the whole session (Turn 2 & 3 NEVER nag again!)
    s1, p1 = _start_http11_mock(model_id="m-loc", reply_text="STAY_LOC_OK")
    s2, p2 = _start_http11_mock(model_id="m-cld", reply_text="CLOUD_OK")
    prompts_nm: list[dict[str, Any]] = []
    try:
        slots = [
            {"slot": 1, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{p1}/v1", "model": "m-loc", "context_window": 8192, "enabled": 1},
            {"slot": 3, "name": "Cloud", "tier": "Cloud", "provider": "openai", "base_url": f"http://127.0.0.1:{p2}/v1", "model": "m-cld", "context_window": 128000, "enabled": 1},
        ]
        rtr = ar.AutoRouterServer(
            slots_provider=lambda: slots,
            states_provider=lambda: {1: ("green", "Ready"), 3: ("green", "Ready")},
            on_confirm_switch=lambda req: (prompts_nm.append(dict(req)), "stay")[1],
            is_auto_select_provider=lambda: True,
        )
        rtr.start()
        try:
            # 6-message payload (>8k, <=8 msgs so pre-routing fold doesn't shrink it) -> proposes Cloud once
            base_msgs = [
                {"role": "system", "content": "Sys"},
                {"role": "user", "content": "Analyze huge log"},
                {"role": "assistant", "content": "Reading", "tool_calls": [{"id": "t1", "type": "function", "function": {"name": "read", "arguments": "{}"}}]},
                {"role": "tool", "tool_call_id": "t1", "content": "log line " * 3200},
                {"role": "assistant", "content": "Next"},
                {"role": "user", "content": "Go"},
            ]
            for extra in ([], [{"role": "assistant", "content": "STAY_LOC_OK"}, {"role": "user", "content": "More"}]):
                req = urllib.request.Request(
                    f"{rtr.base_url}/chat/completions",
                    data=json.dumps({"model": "auto-router", "stream": True, "messages": base_msgs + extra}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=5.0) as resp:
                    txt = resp.read().decode("utf-8", errors="replace")
                assert "STAY_LOC_OK" in txt, txt[:200]
            assert len(prompts_nm) == 1, f"Asked user {len(prompts_nm)} times instead of remembering 'No' after 1st time!"
        finally:
            rtr.stop()

        # 2) Mandatory switch declined on streaming Cline turn -> returns HTTP 200 guidance (stops retries!) & never nags twice
        s_bad, p_bad = _start_http11_mock(model_id="m-bad", fail_status=503)
        prompts_m: list[dict[str, Any]] = []
        try:
            slots_m = [
                {"slot": 1, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{p_bad}/v1", "model": "m-bad", "context_window": 32768, "enabled": 1},
                {"slot": 2, "name": "LAN", "tier": "LAN", "provider": "openai", "base_url": f"http://127.0.0.1:{p2}/v1", "model": "m-cld", "context_window": 65536, "enabled": 1},
            ]
            rtr_m = ar.AutoRouterServer(
                slots_provider=lambda: slots_m,
                states_provider=lambda: {1: ("green", "Ready"), 2: ("green", "Ready")},
                on_confirm_switch=lambda req: (prompts_m.append(dict(req)), "cancel")[1],
                is_auto_select_provider=lambda: True,
            )
            rtr_m.start()
            try:
                for _ in range(2):
                    req_m = urllib.request.Request(
                        f"{rtr_m.base_url}/chat/completions",
                        data=json.dumps({"model": "auto-router", "stream": True, "messages": [{"role": "user", "content": "Same prompt"}]}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                    )
                    with urllib.request.urlopen(req_m, timeout=5.0) as resp_m:
                        txt_m = resp_m.read().decode("utf-8", errors="replace")
                    assert "Clear Cline" in txt_m and "data: [DONE]" in txt_m, txt_m[:300]
                assert len(prompts_m) == 1, f"Mandatory switch nagged {len(prompts_m)} times!"
            finally:
                rtr_m.stop()
        finally:
            s_bad.shutdown(); s_bad.server_close()

        # 3) StreamLoopGuard.snooze() suppresses repeat loop popups for the rest of the turn
        lg = rg.StreamLoopGuard(is_cloud=False, max_think_sec=5.0)
        lg.snooze(now=100.0)
        rep_chunk = "Wait, let me re-check the exact same sentence over and over again. " * 12
        assert lg.feed(thinking=rep_chunk, now=200.0) == (False, "")
    finally:
        s1.shutdown(); s1.server_close()
        s2.shutdown(); s2.server_close()
    return "Switch popups never nag twice, streaming declines return HTTP 200 guidance & loop snooze suppresses repeat popups"


def test_prelaunch_cline_session_archive_and_trim() -> str:
    with tempfile.TemporaryDirectory(prefix="prelaunch_trim_") as td:
        sess_p = Path(td) / "179999_test.messages.json"
        arch_dir = Path(td) / "History"
        msgs: list[dict[str, Any]] = [
            {"id": "m0", "role": "user", "content": [{"type": "text", "text": "<user_input mode='plan'>Audit app</user_input>"}], "ts": 1000},
        ]
        for i in range(12):
            msgs.append({
                "id": f"a{i}", "role": "assistant", "ts": 1001 + i * 2,
                "content": [
                    {"type": "text", "text": f"Implementation Plan Step {i}: checked mod_{i}.py"},
                    {"type": "tool_use", "id": f"tu_{i}", "name": "editor", "input": {"path": f"bin/mod_{i}.py"}},
                ],
            })
            msgs.append({
                "id": f"u{i}", "role": "user", "ts": 1002 + i * 2,
                "content": [{"type": "tool_result", "tool_use_id": f"tu_{i}", "content": f"Bearer tok_test_prelaunch_secret_{i}_xyz987654 " + ("code line output\n" * 600)}],
            })
        msgs.append({"id": "a_mid", "role": "assistant", "content": [{"type": "text", "text": "Plan ready."}], "ts": 2000})
        msgs.append({"id": "u_act", "role": "user", "content": [{"type": "text", "text": "<mode_notice>The user switched from plan mode to act mode before sending this message.</mode_notice>\nProceed"}], "ts": 2001})
        msgs.append({"id": "a_end", "role": "assistant", "content": [{"type": "text", "text": "Starting edits."}], "ts": 2002})
        msgs.append({"id": "u_end", "role": "user", "content": [{"type": "text", "text": "Status?"}], "ts": 2003})
        doc = {"version": 1, "updated_at": 2003, "agent": "cline", "sessionId": "179999_test", "origin": "cli", "system_prompt": "sys", "messages": msgs}
        sess_p.write_text(json.dumps(doc), encoding="utf-8")

        res = bk.archive_and_trim_cline_session_file(sess_p, 32768, archive_dir=arch_dir)
        assert res.get("trimmed") is True and res["after_tokens"] < res["before_tokens"] * 0.5, res
        arch_p = Path(res["archive_path"])
        bkp_p = Path(res["backup_path"])
        assert arch_p.is_file() and bkp_p.is_file(), res
        assert "tok_test_prelaunch_secret_" not in arch_p.read_text(encoding="utf-8"), "Secret leaked into Markdown archive!"
        assert "tok_test_prelaunch_secret_" not in bkp_p.read_text(encoding="utf-8"), "Secret leaked into JSON backup!"

        trimmed_doc = json.loads(sess_p.read_text(encoding="utf-8"))
        tmsgs = trimmed_doc["messages"]
        assert tmsgs[0]["role"] == "user" and tmsgs[1]["role"] == "assistant" and tmsgs[2]["role"] == "user"
        # Zero orphaned tool_result blocks at tail boundary & alternating roles preserved
        for j in range(1, len(tmsgs)):
            assert tmsgs[j]["role"] != tmsgs[j - 1]["role"], [(k, m["role"]) for k, m in enumerate(tmsgs)]
            if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in tmsgs[j]["content"]):
                assert any(isinstance(b, dict) and b.get("type") == "tool_use" for b in tmsgs[j - 1]["content"])
        digest_txt = tmsgs[1]["content"][0]["text"]
        assert str(arch_p) in digest_txt and "mod_0.py" in digest_txt, digest_txt

        # Second run on already-trimmed file MUST be a fast no-op
        res2 = bk.archive_and_trim_cline_session_file(sess_p, 32768, archive_dir=arch_dir)
        assert res2.get("trimmed") is False and res2.get("reason") == "fits", res2

        # Unrecognized schema MUST be a safe no-op
        bad_p = Path(td) / "weird.messages.json"
        bad_p.write_text(json.dumps({"messages": [{"role": "unknown", "content": "x"}] * 2000}), encoding="utf-8")
        assert bk.archive_and_trim_cline_session_file(bad_p, 16384, archive_dir=arch_dir).get("trimmed") is False
    return "Pre-launch .messages.json archive & atomic trim (zero orphans, redacted, safe no-op) OK"


def test_local_kv_prewarm_and_instant_user_cancel() -> str:
    import llm as rg

    seen: list[dict[str, Any]] = []

    class _PrewarmMockH(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def log_message(self, *_a: Any) -> None: return
        def do_GET(self) -> None:
            raw = json.dumps({"data": [{"id": "m-warm", "status": {"value": "loaded"}}]}).encode("utf-8")
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or "0")).decode("utf-8"))
            seen.append(body)
            if int(body.get("max_tokens") or 0) == 1 and not body.get("stream") and body.get("messages", [{}])[-1].get("content") == "SLOW_WARM":
                time.sleep(3.0)
            if body.get("stream"):
                self.send_response(200); self.send_header("Content-Type", "text/event-stream")
                self.send_header("Transfer-Encoding", "chunked"); self.end_headers(); self.wfile.flush()
                _write_chunked(self, _make_sse_chunk("m-warm", content="USER_FAST", finish="stop") + b"data: [DONE]\n\n")
            else:
                raw = json.dumps({"id": "w1", "object": "chat.completion", "model": "m-warm", "choices": [{"index": 0, "message": {"role": "assistant", "content": "."}, "finish_reason": "stop"}]}).encode("utf-8")
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw))); self.end_headers()
                try: self.wfile.write(raw); self.wfile.flush()
                except OSError: pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _PrewarmMockH)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = int(srv.server_address[1])
    try:
        with tempfile.TemporaryDirectory(prefix="kv_warm_") as td:
            cdir, sess_p = Path(td) / "History", Path(td) / "sess.messages.json"
            sess_p.write_text(json.dumps({"messages": [
                {"role": "user", "content": [{"type": "text", "text": "Inspect"}]},
                {"role": "assistant", "content": [{"type": "text", "text": "Ok"}, {"type": "tool_use", "id": "u1", "name": "read_files", "input": {"path": "a.py"}}]},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "u1", "content": "print(1)"}]},
            ]}), encoding="utf-8")
            rg.save_kv_prefix_snapshot(cdir, "plan", {"role": "system", "content": "SYS_EXACT"}, [{"type": "function", "function": {"name": "read_files", "parameters": {"type": "object", "properties": {}}}}])
            slots = [
                {"slot": 1, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "model": "m-warm", "context_window": 32768, "enabled": 1},
                {"slot": 3, "name": "Cloud", "tier": "Cloud", "provider": "gemini", "base_url": "", "model": "gemini-4", "context_window": 1000000, "enabled": 1},
            ]
            phases: list[str] = []
            rtr = ar.AutoRouterServer(
                slots_provider=lambda: slots, states_provider=lambda: {1: ("green", "Ready"), 3: ("green", "Ready")},
                on_thinking_progress=lambda info: phases.append(str(info.get("phase") or "")),
            )
            rtr.start()
            try:
                assert rtr.prewarm_local_context(slots[1], sess_p, cdir, mode="plan") is False
                assert rtr.prewarm_local_context(slots[0], sess_p, cdir, mode="plan") is True
                t_end = time.time() + 4.0
                while time.time() < t_end and "warm_ready" not in phases: time.sleep(0.05)
                assert "warm_ready" in phases and seen and seen[0].get("max_tokens") == 1 and seen[0].get("cache_prompt") is True
                assert seen[0]["messages"][0]["content"] == "SYS_EXACT" and len(seen[0].get("tools") or []) == 1
                sess_p.write_text(json.dumps({"messages": [{"role": "user", "content": [{"type": "text", "text": "SLOW_WARM"}]}]}), encoding="utf-8")
                assert rtr.prewarm_local_context(slots[0], sess_p, cdir, mode="plan") is True
                time.sleep(0.15)
                t0 = time.monotonic()
                req = urllib.request.Request(f"{rtr.base_url}/chat/completions", data=json.dumps({"model": "auto-router", "stream": True, "messages": [{"role": "user", "content": "Real"}]}).encode("utf-8"), headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=5.0) as resp:
                    txt = resp.read().decode("utf-8", errors="replace")
                assert "USER_FAST" in txt and (time.monotonic() - t0) < 1.5, (txt[:150], time.monotonic() - t0)
            finally: rtr.stop()
    finally: srv.shutdown(); srv.server_close()

    # Verify plain-English HTTP 400 context-overflow translation + live n_ctx learning + managed LocalLLM discovery priority
    import llm as hld
    assert hld.LOCAL_LLM_PORTS[0][0] == 11438, hld.LOCAL_LLM_PORTS
    raw_400 = '{"error":{"code":400,"message":"request (8757 tokens) exceeds the available context size (8192 tokens), try increasing it","type":"exceed_context_size_error","n_prompt_tokens":8757,"n_ctx":8192}}'
    friendly = ar.format_user_friendly_router_error(400, raw_400, slot_name="Local LLM (:1234)", model_id="qwen4-35b-a3b", base_url="http://127.0.0.1:1234/v1", snum=1)
    assert "8,192" in friendly and "32,768" in friendly and "exceed_context_size_error" not in friendly and "{" not in friendly, friendly

    class _Ctx400H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def log_message(self, *_a: Any) -> None: return
        def do_POST(self) -> None:
            _ = self.rfile.read(int(self.headers.get("Content-Length") or "0"))
            b = raw_400.encode("utf-8")
            self.send_response(400); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    s400 = ThreadingHTTPServer(("127.0.0.1", 0), _Ctx400H)
    threading.Thread(target=s400.serve_forever, daemon=True).start()
    try:
        p400 = int(s400.server_address[1])
        r400 = ar.AutoRouterServer(
            slots_provider=lambda: [{"slot": 9, "name": "Local LLM (:1234)", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{p400}/v1", "model": "qwen4", "context_window": 65536, "enabled": 1}],
            states_provider=lambda: {9: ("green", "Ready")},
        )
        r400.start()
        try:
            req4 = urllib.request.Request(f"{r400.base_url}/chat/completions", data=json.dumps({"model": "auto-router", "stream": True, "messages": [{"role": "user", "content": "Hi"}]}).encode("utf-8"), headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req4, timeout=5.0) as resp4:
                body4 = resp4.read().decode("utf-8", errors="replace")
            assert "8,192" in body4 and "exceed_context_size_error" not in body4 and "data: [DONE]" in body4, body4[:300]
            assert bk.get_live_slot_context(9) == 8192, bk.get_live_slot_context(9)
        finally:
            r400.stop()
    finally:
        s400.shutdown(); s400.server_close()
    return "LocalLLM KV-cache pre-warm OK"


def test_sse_timeout_after_keepalive_and_manual_no_switch() -> str:
    # 1) Upstream hangs past upstream_timeout AFTER early SSE keepalive headers were already sent ->
    #    MUST emit valid SSE chunk with finish_reason="stop" + data: [DONE], NEVER raw "HTTP/1.1 502"!
    class _SlowTimeoutH(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def log_message(self, *_a: Any) -> None: return
        def do_GET(self) -> None:
            raw = json.dumps({"data": [{"id": "m-slow", "status": {"value": "loaded"}}]}).encode("utf-8")
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
        def do_POST(self) -> None:
            _ = self.rfile.read(int(self.headers.get("Content-Length") or "0"))
            time.sleep(2.5)

    slow_srv = ThreadingHTTPServer(("127.0.0.1", 0), _SlowTimeoutH)
    threading.Thread(target=slow_srv.serve_forever, daemon=True).start()
    backup_hits: list[int] = []
    ok_srv, ok_port = _start_http11_mock(model_id="m-backup", reply_text="SHOULD_NOT_RUN")
    req_cls: Any = ok_srv.RequestHandlerClass
    orig_do_post = req_cls.do_POST

    def _counting_post(self_h: Any) -> None:
        backup_hits.append(1)
        orig_do_post(self_h)

    req_cls.do_POST = _counting_post
    err_srv, err_port = _start_http11_mock(model_id="m-err500", fail_status=500)
    try:
        slow_port = int(slow_srv.server_address[1])
        slots_slow = [
            {"slot": 1, "name": "Local Backup", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{ok_port}/v1", "model": "m-backup", "context_window": 32768, "enabled": 1},
            {"slot": 2, "name": "LAN Slow", "tier": "LAN", "provider": "openai", "base_url": f"http://127.0.0.1:{slow_port}/v1", "model": "m-slow", "context_window": 32768, "enabled": 1},
        ]
        rtr_to = ar.AutoRouterServer(
            slots_provider=lambda: slots_slow,
            states_provider=lambda: {1: ("green", "Ready"), 2: ("green", "Ready")},
            selected_slots_provider=lambda: [2],
            is_auto_select_provider=lambda: False,
            upstream_timeout=0.75,
            sse_keepalive_sec=0.2,
        )
        rtr_to.start()
        try:
            req_to = urllib.request.Request(
                f"{rtr_to.base_url}/chat/completions",
                data=json.dumps({"model": "auto-router", "stream": True, "messages": [{"role": "user", "content": "Hi"}]}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req_to, timeout=5.0) as resp_to:
                raw_sse = resp_to.read().decode("utf-8", errors="replace")
            assert resp_to.status == 200 and ": keepalive" in raw_sse, raw_sse[:300]
            assert "HTTP/1.1 502" not in raw_sse and '"finish_reason": "stop"' in raw_sse and "data: [DONE]" in raw_sse, raw_sse[:400]
            assert "[Auto Select is OFF]" in raw_sse and "LAN Slow" in raw_sse, raw_sse[:400]
            assert backup_hits == [], f"Manual mode MUST NEVER switch to Slot 1 on timeout: {backup_hits}"
        finally:
            rtr_to.stop()

        slots_man = [
            {"slot": 1, "name": "Local Online", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{ok_port}/v1", "model": "m-backup", "context_window": 32768, "enabled": 1},
            {"slot": 2, "name": "LAN Pinned", "tier": "LAN", "provider": "openai", "base_url": f"http://127.0.0.1:{err_port}/v1", "model": "m-err500", "context_window": 32768, "enabled": 1},
        ]
        for label, sel_list, st_map, expect_sub in (
            ("offline", [2], {1: ("green", "Ready"), 2: ("red", "Offline: unreachable")}, "currently offline"),
            ("http500", [2], {1: ("green", "Ready"), 2: ("green", "Ready")}, "failed to complete"),
            ("empty", [], {1: ("green", "Ready"), 2: ("green", "Ready")}, "No LLM Server / Model is currently selected"),
        ):
            def _mk_slots(s: list[dict[str, Any]] = slots_man) -> list[dict[str, Any]]:
                return s

            def _mk_states(m: dict[int, tuple[str, str]] = st_map) -> dict[int, tuple[str, str]]:
                return m

            def _mk_sel(sl: list[int] = sel_list) -> list[int]:
                return sl

            rtr_m = ar.AutoRouterServer(
                slots_provider=_mk_slots,
                states_provider=_mk_states,
                selected_slots_provider=_mk_sel,
                is_auto_select_provider=lambda: False,
            )
            rtr_m.start()
            try:
                req_m = urllib.request.Request(
                    f"{rtr_m.base_url}/chat/completions",
                    data=json.dumps({"model": "auto-router", "stream": True, "messages": [{"role": "user", "content": f"Test {label}"}]}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req_m, timeout=5.0) as resp_m:
                    txt_m = resp_m.read().decode("utf-8", errors="replace")
                assert "[Auto Select is OFF]" in txt_m and expect_sub in txt_m and "data: [DONE]" in txt_m, (label, txt_m[:400])
                assert "Local Online" in txt_m, (label, txt_m[:400])
                assert backup_hits == [], f"Manual mode switched to Slot 1 during {label}!"
            finally:
                rtr_m.stop()
    finally:
        slow_srv.shutdown(); slow_srv.server_close()
        ok_srv.shutdown(); ok_srv.server_close()
        err_srv.shutdown(); err_srv.server_close()
    return "SSE keepalive timeout clean finish_reason + strict Auto-Select-OFF pinning (0 switches) OK"


def test_ollama_ctx_cap_and_oversized_tool_trim() -> str:
    live_ctx_val = [262144]

    class _OllProbeH(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def log_message(self, *_a: Any) -> None: return
        def _send(self, obj: dict[str, Any]) -> None:
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
        def do_GET(self) -> None:
            if self.path.startswith("/api/ps"):
                return self._send({"models": [{"name": "qwen-lan:q8_0", "context_length": live_ctx_val[0]}]})
            if self.path.endswith("/models") or self.path.startswith("/api/tags"):
                return self._send({"data": [{"id": "qwen-lan:q8_0"}], "models": [{"name": "qwen-lan:q8_0"}]})
            self._send({})

    osrv = ThreadingHTTPServer(("127.0.0.1", 0), _OllProbeH)
    threading.Thread(target=osrv.serve_forever, daemon=True).start()
    try:
        oport = int(osrv.server_address[1])
        slot = {"slot": 8, "name": "LAN Ollama", "tier": "LAN", "provider": "openai", "base_url": f"http://127.0.0.1:{oport}/ollama/v1", "model": "qwen-lan:q8_0", "context_window": 32768, "enabled": 1}
        bk._LIVE_CTX_CACHE.pop(8, None)
        col, msg = bk.probe_llm_slot(slot, web_search_on=False, verify_inference=False)
        assert col in ("green", "amber") and bk.get_live_slot_context(8) == 32768, (col, msg, bk.get_live_slot_context(8))
        live_ctx_val[0] = 16384
        col2, msg2 = bk.probe_llm_slot(slot, web_search_on=False, verify_inference=False)
        assert col2 in ("green", "amber") and bk.get_live_slot_context(8) == 16384, (col2, msg2, bk.get_live_slot_context(8))

        short_giant = {
            "model": "qwen-lan:q8_0",
            "messages": [
                {"role": "system", "content": "You are Cline."},
                {"role": "user", "content": "Read module headers."},
                {"role": "assistant", "content": "Reading.", "tool_calls": [{"id": "t1", "type": "function", "function": {"name": "read_files", "arguments": "{}"}}]},
                {"role": "tool", "tool_call_id": "t1", "content": ("def fn_line(): pass\n" * 8000)},
            ],
        }
        assert ar.estimate_payload_tokens(short_giant) > 45000
        bk.set_live_slot_context(8, 32768)
        rtr = ar.AutoRouterServer(slots_provider=lambda: [slot], states_provider=lambda: {8: ("green", "Ready")})
        out_b, cinfo = rtr._maybe_proactive_compact_for_slot(short_giant, slot, is_cloud_slot=False)
        assert cinfo.get("compacted") is True and ar.estimate_payload_tokens(out_b) < 25000, cinfo
        assert "start_line and end_line" in str(out_b["messages"][-1]["content"]), str(out_b["messages"][-1]["content"])[:300]
    finally:
        bk._LIVE_CTX_CACHE.pop(8, None)
        osrv.shutdown(); osrv.server_close()
    return "Ollama 262k probe cap to hub.db context_window + short-session oversized tool trim OK"


def test_live_mid_session_llm_switch_and_cloud_plan_verify() -> str:
    # 1) Live mid-session hot-switch across LLM 1 -> LLM 2 on same AutoRouterServer without restart
    s1, p1 = _start_http11_mock(model_id="qwen-local", reply_text="LOCAL_PLAN_V1")
    s2, p2 = _start_http11_mock(model_id="gemini-cloud", reply_text="CLOUD_RESUMED_OK")
    active_sel = [[1]]
    try:
        slots = [
            {"slot": 1, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{p1}/v1", "model": "qwen-local", "context_window": 32768, "enabled": 1},
            {"slot": 3, "name": "Cloud", "tier": "Cloud", "provider": "openai", "base_url": f"http://127.0.0.1:{p2}/v1", "model": "gemini-cloud", "context_window": 1000000, "enabled": 1},
        ]
        rtr = ar.AutoRouterServer(
            slots_provider=lambda: slots,
            states_provider=lambda: {1: ("green", "Ready"), 3: ("green", "Ready")},
            selected_slots_provider=lambda: active_sel[0],
            is_auto_select_provider=lambda: False,
        )
        rtr.start()
        try:
            msgs = [{"role": "user", "content": "Draft a plan to refactor bin/llm.py"}]
            req1 = urllib.request.Request(f"{rtr.base_url}/chat/completions", data=json.dumps({"model": "auto-router", "stream": True, "messages": msgs}).encode("utf-8"), headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req1, timeout=5.0) as r1:
                assert "LOCAL_PLAN_V1" in r1.read().decode("utf-8") and rtr.last_route.get("slot") == 1
            # Switch manually to Slot 3 mid-session (same AutoRouterServer, zero restart) and resume!
            active_sel[0] = [3]
            msgs_t2 = msgs + [
                {"role": "assistant", "content": "LOCAL_PLAN_V1", "tool_calls": [{"id": "tc_loc_1", "type": "function", "function": {"name": "read_files", "arguments": "{}"}}]},
                {"role": "tool", "tool_call_id": "tc_loc_1", "content": "file content ok"},
                {"role": "user", "content": "Review the plan above and continue."},
            ]
            req2 = urllib.request.Request(f"{rtr.base_url}/chat/completions", data=json.dumps({"model": "auto-router", "stream": True, "messages": msgs_t2}).encode("utf-8"), headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req2, timeout=5.0) as r2:
                assert "CLOUD_RESUMED_OK" in r2.read().decode("utf-8") and rtr.last_route.get("slot") == 3
        finally:
            rtr.stop()
    finally:
        s1.shutdown(); s1.server_close()
        s2.shutdown(); s2.server_close()

    # 2) Low-token Cloud Plan Verification: secret redaction, strict-secret block & verdict parsing
    turns = [
        ("user", "Refactor storage schema safely using fake_token=sk-dummy1234567890abcdef123456"),
        ("assistant", "Checking files."),
        ("assistant", "Implementation Plan:\n1. Add migration helper in bin/storage.py.\n2. Run pytest & mypy.\n3. Verify rollback path."),
        ("assistant", "Ready."),
    ]
    ureq, plan = ar.extract_latest_plan_outline(turns)
    assert "sk-dummy1234567890abcdef123456" not in ureq and "Implementation Plan:" in plan, (ureq, plan)

    cloud_slot = {"slot": 3, "name": "Cloud Gemini", "tier": "Cloud", "provider": "gemini", "model": "gemini-4-neon", "context_window": 1000000, "max_tokens": 4096, "enabled": 1}
    fake_pem = "Use dummy " + "-----BEGIN " + "RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\n-----END RSA PRIVATE KEY-----"
    blocked = ar.verify_plan_with_cloud_slot(cloud_slot, fake_pem, plan)
    assert blocked["ok"] is False and blocked.get("blocked_sensitive") is True, blocked

    seen_calls: list[dict[str, Any]] = []

    def _mock_chat(slot: dict[str, Any], prompt: str, **kw: Any) -> tuple[bool, str, dict[str, Any]]:
        seen_calls.append({"slot": slot, "prompt": prompt, "kw": kw})
        return True, "1. **Verdict:** `REVISE` — add an explicit SQLite backup step.\n2. **Risks:** Missing rollback test.", {"duration_ms": 420}

    rev = ar.verify_plan_with_cloud_slot(cloud_slot, "Refactor storage schema safely", plan, project_name="AI Primer Agent", project_type="Python", chat_fn=_mock_chat)
    assert rev["ok"] is True and rev["verdict"] == "REVISE" and "SQLite backup" in rev["critique"] and len(seen_calls) == 1, rev
    assert seen_calls[0]["kw"].get("web_search_enabled") is False
    gem_in = {
        "model": "gemini-4-neon",
        "messages": [
            {"role": "assistant", "content": None, "reasoning_content": "qwen internal thoughts", "tool_calls": [{"id": "q_tc_1", "type": "function", "function": {"name": "read_files", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "q_tc_1", "content": "ok"},
            {"role": "user", "content": "Verify above."},
        ],
    }
    gem_out = ar.sanitize_payload_for_provider(gem_in, "gemini", "https://generativelanguage.googleapis.com/v1beta/openai")
    a0 = gem_out["messages"][0]
    assert "reasoning_content" not in a0 and a0["tool_calls"][0]["extra_content"]["google"]["thought_signature"] == ar._GEMINI_DUMMY_THOUGHT_SIG, a0
    return "Live mid-session LLM hot-switch (zero restart) + Cloud Plan Verification OK"


def run_all(*, live_llm: bool = False) -> tuple[int, int, list[tuple[str, bool, str]]]:
    tests = [
        ("TRANSPORT-01", test_cline_http11_post_header_pause_and_keepalives),
        ("TRANSPORT-02", test_cline_http11_midstream_abort_no_duplicate_headers),
        ("TRANSPORT-03", test_cline_http11_failover_slot1_to_slot2),
        ("TRANSPORT-04", test_chat_http11_post_header_pause_and_fast_cancel),
        ("TRANSPORT-05", test_win32_toolhelp_ctypes_and_child_profile_gate),
        ("TRANSPORT-06", test_proactive_context_archiving_and_pruning),
        ("TRANSPORT-07", test_zero_switch_popup_after_pre_routing_archive_and_failure_logging),
        ("TRANSPORT-08", test_switch_prompt_never_nags_twice_and_actionable_options),
        ("TRANSPORT-09", test_prelaunch_cline_session_archive_and_trim),
        ("TRANSPORT-10", test_local_kv_prewarm_and_instant_user_cancel),
        ("TRANSPORT-11", test_sse_timeout_after_keepalive_and_manual_no_switch),
        ("TRANSPORT-12", test_ollama_ctx_cap_and_oversized_tool_trim),
        ("TRANSPORT-13", test_live_mid_session_llm_switch_and_cloud_plan_verify),
    ]
    if live_llm:
        tests.append(("TRANSPORT-LIVE", run_live_llm_smoke))
    results: list[tuple[str, bool, str]] = []
    passed = 0
    for tid, fn in tests:
        try:
            msg = fn()
            results.append((tid, True, msg))
            passed += 1
        except Exception as ex:
            results.append((tid, False, f"{type(ex).__name__}: {ex}"))
    return passed, len(tests), results


def main() -> int:
    ap = argparse.ArgumentParser(description="HTTP/1.1 LLM Transport Contract Tests (Cline & Chat UI)")
    ap.add_argument("--live-llm", action="store_true", help="Also run a live 1-turn Cline + Chat smoke check against an online LLM")
    args = ap.parse_args()
    passed, total, results = run_all(live_llm=args.live_llm)
    print(f"=== LLM Transport Contract Suite ({passed}/{total} passed) ===")
    for tid, ok, msg in results:
        print(f"  [{'PASS' if ok else 'FAIL'}] {tid}: {msg}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())

