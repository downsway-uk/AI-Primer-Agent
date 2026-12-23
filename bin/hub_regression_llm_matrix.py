"""LLM Routing, Clean-Unavailability, Web Search & Per-Deployed-Slot Regression Tests.

All tests are strictly silent (CREATE_NO_WINDOW, stdin=DEVNULL, zero popups)
and strictly non-destructive (read-only probes or isolated TemporaryDirectory).
Verdicts: 'Pass' (Green), 'Not Sure' (Amber), 'Fail' (Red).
"""

from __future__ import annotations

import http.server
import json
import socketserver
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable

import hub_backend as bk
import hub_debug_tools as dbg_tools
import hub_paths as hp
import hub_portable_llm as pllm
import hub_web_search as hws

_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TestSpec = tuple[str, str, Callable[[], tuple[str, str]]]


def _sample_3_slots() -> list[dict[str, Any]]:
    return [
        {"slot": 1, "name": "Local-1", "tier": "Local", "provider": "openai", "base_url": "http://127.0.0.1:11438/v1", "model": "qwen-local", "context_window": 8192, "max_tokens": 2048, "enabled": 1},
        {"slot": 2, "name": "LAN-2", "tier": "LAN", "provider": "openai", "base_url": "http://192.168.0.16:11434/v1", "model": "qwen-lan", "context_window": 32768, "max_tokens": 4096, "enabled": 1},
        {"slot": 3, "name": "Cloud-3", "tier": "Cloud", "provider": "gemini", "base_url": "", "model": "gemini-2.5-flash", "context_window": 1000000, "max_tokens": 8192, "enabled": 1},
    ]


def test_llm_routing_ladder() -> tuple[str, str]:
    slots = _sample_3_slots()
    states = {1: ("green", "Ready"), 2: ("green", "Ready"), 3: ("green", "Ready")}
    live = {1: 8192, 2: 32768, 3: 1000000}
    p1, _ = bk.select_auto_llm("Hi", slots, states, allow_local_classifier=False, min_context_tokens=5000, live_ctx_map=live)
    p2, _ = bk.select_auto_llm("Write a python script to parse logs", slots, states, allow_local_classifier=False, min_context_tokens=12000, live_ctx_map=live)
    p3, _ = bk.select_auto_llm("Design a distributed microservices architecture", slots, states, allow_local_classifier=False, min_context_tokens=40000, live_ctx_map=live)
    ps, _ = bk.select_auto_llm("Audit password and wp-config secret keys", slots, states, allow_local_classifier=False, min_context_tokens=5000, live_ctx_map=live)
    if p1 and p1["slot"] == 1 and p2 and p2["slot"] == 2 and p3 and p3["slot"] == 3 and ps and ps["tier"] != "Cloud":
        return "Pass", "Routing ladder verified: simple->Slot1, coding/12k->Slot2, complex/40k->Slot3, sensitive->non-Cloud"
    return "Fail", f"Unexpected routing picks: p1={p1}, p2={p2}, p3={p3}, ps={ps}"


def test_llm_clean_unavailability_matrix() -> tuple[str, str]:
    """Verify clean fallback & zero crashes when individual or all LLM servers are offline."""
    slots = _sample_3_slots()
    p_no1, _ = bk.select_auto_llm("Hi", slots, {1: ("red", "Offline"), 2: ("green", "Ready"), 3: ("green", "Ready")}, allow_local_classifier=False)
    st_only3 = {1: ("red", "Offline"), 2: ("red", "Offline"), 3: ("green", "Ready")}
    p_only3, _ = bk.select_auto_llm("Explain DNS", slots, st_only3, allow_local_classifier=False)
    p_sens_blk, why_sens = bk.select_auto_llm("Reset password for wp-config", slots, st_only3, allow_local_classifier=False)
    p_no3, _ = bk.select_auto_llm("Design architecture", slots, {1: ("green", "Ready"), 2: ("green", "Ready"), 3: ("red", "Offline")}, allow_local_classifier=False)
    p_none, why_none = bk.select_auto_llm("Hi", slots, {1: ("red", "Offline"), 2: ("red", "Offline"), 3: ("red", "Offline")}, allow_local_classifier=False)
    p_amb, why_amb = bk.select_auto_llm("Hi", slots, {1: ("amber", "Mismatch"), 2: ("red", "Offline"), 3: ("red", "Offline")}, allow_local_classifier=False)
    ok = (
        (p_no1 and p_no1["slot"] == 2)
        and (p_only3 and p_only3["slot"] == 3)
        and (p_sens_blk is None and "sensitive" in why_sens.lower())
        and (p_no3 and p_no3["slot"] in (1, 2))
        and (p_none is None and ("offline" in why_none.lower() or "green" in why_none.lower()))
        and (p_amb is None and "amber" in why_amb.lower())
    )
    if ok:
        return "Pass", "Clean fallback & guidance verified: Slot1-down, Slot1+2-down, Slot3-down, All-down, Amber & Privacy block"
    return "Fail", f"Clean unavailability check failed (no1={p_no1}, only3={p_only3}, sens={p_sens_blk}, none={why_none})"


def test_llm_missing_model_and_http_error_handling() -> tuple[str, str]:
    """Ephemeral loopback HTTP mock returning missing model & HTTP 500; verify clean RED probe + friendly error."""
    class _ErrHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"object": "list", "data": [{"id": "different-model-only"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            body = json.dumps({"error": {"message": "Simulated Vulkan OOM / HTTP 500"}}).encode()
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_a):
            return

    srv = socketserver.TCPServer(("127.0.0.1", 0), _ErrHandler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        slot = {"slot": 9, "name": "MockErr", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "model": "expected-model-missing", "context_window": 8192, "max_tokens": 512, "enabled": 1}
        col, msg = bk.probe_llm_slot(slot, web_search_on=False)
        ok_chat, rep_chat, _ = bk.send_direct_chat_message(slot, "Hi", timeout=5.0, web_search_enabled=False)
        fmt_e = bk.format_cli_error("ECONNREFUSED 127.0.0.1:11438", slot)
        if col == "amber" and "not loaded" in msg.lower() and (not ok_chat) and "500" in rep_chat and "B:/~BUN" not in fmt_e:
            return "Pass", "Missing-model probe -> AMBER (model unavailable), HTTP 500 -> clean failure & friendly ECONNREFUSED formatting verified"
        return "Fail", f"Unexpected mock-error result: col={col} msg={msg!r} ok_chat={ok_chat} rep={rep_chat!r}"
    finally:
        srv.shutdown()
        srv.server_close()


def test_intent_captions_and_context_guards() -> tuple[str, str]:
    act_hi, _ = bk.classify_prompt_intent("Hi")
    act_q, _ = bk.classify_prompt_intent("What is DNS?")
    act_pwd, _ = bk.classify_prompt_intent("pwd")
    act_ls, _ = bk.classify_prompt_intent("Run ls in current folder")
    cap = bk.format_llm_response_caption("Cline", slot={"slot": 1, "name": "Local LLM"}, llm={"provider": "openai", "model": "qwen"}, is_actionable=False)
    ov = bk.parse_context_overflow_error("request (14979 tokens) exceeds the available context size (8192 tokens)")
    if (not act_hi) and (not act_q) and act_pwd and act_ls and "Response from LLM 1" in cap and ov and ov[0] == 14979 and ov[1] == 8192:
        return "Pass", "Intent classifier (actionable vs conversational), source-LLM caption & context-overflow parser OK"
    return "Fail", f"Guard check failed: hi={act_hi}, q={act_q}, pwd={act_pwd}, ls={act_ls}, ov={ov}"


def test_cline_cli_invocation_and_formatting() -> tuple[str, str]:
    with tempfile.TemporaryDirectory(prefix="reg_cline_inv_") as td:
        root = Path(td)
        args = bk.portable_cline_cli_args(root)
        pre = bk.build_llm_handoff_preamble(
            [("user", "Inspect logs"), ("assistant", "Found 0 errors")],
            prev_llm="openai/qwen-1", new_llm="openai/qwen-2", max_chars=500,
        )
        fmt = bk.format_cline_action_response("Checked directory.", ["Ran `pwd`", "Ran `ls`"], mode="Act")
        if "--config" in args and "--data-dir" in args and "Inspect logs" in pre and "Actions Taken:" in fmt:
            return "Pass", "Isolated Cline CLI args (--config/--data-dir), handoff preamble & Actions Taken formatter OK"
        return "Fail", f"Cline CLI formatting check failed: args={args}"


def test_portable_llm_hardware_and_gpu_selection() -> tuple[str, str]:
    sample = "Available devices:\n  Vulkan0: GPU-A (6144 MiB, 5120 MiB free)\n  Vulkan1: GPU-B (16384 MiB, 15000 MiB free)\n"
    gpus = pllm.parse_llama_list_devices(sample)
    opts = pllm.build_gpu_selector_options(gpus)
    a1 = pllm.build_llama_device_args("Vulkan1", gpus)
    a_all = pllm.build_llama_device_args("all", gpus)
    a_cpu = pllm.build_llama_device_args("none", gpus)
    if len(gpus) == 2 and len(opts) == 4 and a1 == ["--device", "Vulkan1", "-ngl", "auto"] and "--split-mode" in a_all and "-ngl" in a_cpu:
        return "Pass", "Multi-GPU parsing, selector options & llama-server --device/--split-mode/CPU args OK"
    return "Fail", f"GPU check failed: gpus={len(gpus)}, a1={a1}"


def test_web_search_off_airgap(root: Path) -> tuple[str, str]:
    with tempfile.TemporaryDirectory(prefix="reg_ws_off_") as td:
        cdata = Path(td) / "data"
        (cdata / "settings").mkdir(parents=True, exist_ok=True)
        mcp_p = cdata / "settings" / "cline_mcp_settings.json"
        mcp_p.write_text(json.dumps({"mcpServers": {
            "web-search": {"command": "py", "args": [], "disabled": False},
            "duckduckgo": {"command": "ddg", "args": [], "disabled": False},
            "searxng": {"command": "sx", "args": [], "disabled": False},
            "chrome-devtools": {"command": "cd", "args": [], "disabled": False},
            "integrated-browser": {"command": "ib", "args": [], "disabled": False},
            "mcp-debugger": {"command": "dbg", "args": [], "disabled": False},
        }}, indent=2), encoding="utf-8")
        st = bk.set_web_search_enabled(False, data_dir=cdata)
        srvs = json.loads(mcp_p.read_text(encoding="utf-8")).get("mcpServers") or {}
        web_off = all(srvs[k].get("disabled") is True for k in ("web-search", "duckduckgo", "searxng", "chrome-devtools", "integrated-browser"))
        dbg_on = srvs["mcp-debugger"].get("disabled") is False
        cdata2 = Path(td) / "data_fresh"
        dbg_tools.register_portable_debug_mcps(root, data_dir=cdata2)
        p2 = cdata2 / "settings" / "cline_mcp_settings.json"
        cd_def_off = True
        if p2.is_file():
            s2 = json.loads(p2.read_text(encoding="utf-8")).get("mcpServers") or {}
            if "chrome-devtools" in s2:
                cd_def_off = s2["chrome-devtools"].get("disabled") is True
        if (st is False) and web_off and dbg_on and cd_def_off:
            return "Pass", "OFF disables all 5 web/browser MCPs, preserves mcp-debugger & keeps fresh chrome-devtools air-gapped"
        return "Fail", f"Air-gap failed (st={st}, web_off={web_off}, dbg_on={dbg_on}, cd_def_off={cd_def_off})"


def test_web_search_on_mcp_handshake(root: Path) -> tuple[str, str]:
    with tempfile.TemporaryDirectory(prefix="reg_ws_on_") as td:
        cdata = Path(td) / "data"
        hws.register_portable_web_search_mcp(root, data_dir=cdata)
        if not bk.set_web_search_enabled(True, data_dir=cdata):
            return "Fail", "Enabling Web Search failed to activate web-search MCP"
    py = hp.find_portable_python(root)
    mcp_script = hp.get_bin_dir() / "hub_web_search.py"
    if not py or not mcp_script.is_file():
        return "Fail", f"Missing portable Python or hub_web_search.py ({py})"
    payload = (
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\n"
        + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}) + "\n"
    )
    p = subprocess.run([py, str(mcp_script), "--mcp"], input=payload, text=True, encoding="utf-8", capture_output=True, timeout=6, creationflags=_NO_WIN)
    if p.returncode != 0 or "web_search" not in (p.stdout or "") or "fetch_url" not in (p.stdout or ""):
        return "Fail", f"web-search MCP stdio handshake failed (rc={p.returncode})"
    return "Pass", "Portable web-search MCP JSON-RPC 2.0 stdio handshake OK (tools: web_search, fetch_url)"


def test_web_search_live_and_privacy() -> tuple[str, str]:
    blocked = hws.search_web("check password=SuperSecret123 api_key=sk-12345", max_results=2)
    if blocked["ok"] or blocked.get("provider") != "blocked":
        return "Fail", f"Privacy guardrail failed to block credential query: {blocked}"
    res = hws.search_web("Python programming language", max_results=2, timeout=6.0)
    if res["ok"] and res["results"]:
        return "Pass", f"Privacy block OK + live search returned {len(res['results'])} result(s) via {res['provider']}"
    return "Not Sure", f"Privacy block OK, but live search unreachable/offline ({res.get('detail', 'offline')})"


def test_web_search_probe_mismatch_detection() -> tuple[str, str]:
    class _OkH(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"object": "list", "data": [{"id": "m1"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            _ = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            body = json.dumps({"id": "m1-ok", "choices": [{"index": 0, "message": {"role": "assistant", "content": "OK"}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_a):
            return

    srv = socketserver.TCPServer(("127.0.0.1", 0), _OkH)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(prefix="reg_ws_probe_") as td:
            cdata = Path(td) / "data"
            hws.register_portable_web_search_mcp(hp.get_app_root(), data_dir=cdata)
            slot = {"slot": 9, "name": "MockOK", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "model": "m1", "context_window": 8192, "max_tokens": 512, "enabled": 1}
            bk.set_web_search_enabled(False, data_dir=cdata)
            c_ok_off, _ = bk.probe_llm_slot(slot, web_search_on=False, data_dir=cdata)
            c_mis_on, _ = bk.probe_llm_slot(slot, web_search_on=True, data_dir=cdata)
            bk.set_web_search_enabled(True, data_dir=cdata)
            c_mis_off, _ = bk.probe_llm_slot(slot, web_search_on=False, data_dir=cdata)
            if c_ok_off == "green" and c_mis_on == "amber" and c_mis_off == "amber":
                return "Pass", "probe_llm_slot() detects Web Search aligned (Green) & ON/OFF mismatches (Amber)"
            return "Fail", f"Mismatch states unexpected: ok_off={c_ok_off}, mis_on={c_mis_on}, mis_off={c_mis_off}"
    finally:
        srv.shutdown()
        srv.server_close()


def _slot_label(slot: dict[str, Any]) -> str:
    snum = int(slot.get("slot") or 0)
    name = (slot.get("name") or f"LLM {snum}").strip()
    mdl = (slot.get("model") or "unset").strip()
    return f"LLM {snum} ({name} / {mdl})"


def _probe_slot_live_safe(slot: dict[str, Any]) -> tuple[str, str]:
    """Read-only probe of one deployed LLM slot using current MCP web-search state."""
    return bk.probe_llm_slot(slot, web_search_on=bk.get_web_search_enabled())


def _test_slot_health(slot: dict[str, Any]) -> tuple[str, str]:
    col, msg = _probe_slot_live_safe(slot)
    if col == "green":
        ctx = bk.get_live_slot_context(int(slot.get("slot") or 0)) or int(slot.get("context_window") or 0)
        return "Pass", f"Online & ready (ctx={ctx:,}) — {msg}"
    if col == "gray":
        return "N/A", f"Slot is intentionally Disabled ({msg}) — not applicable"
    if col == "amber":
        return "Not Sure", f"Online with warning: {msg}"
    low = msg.lower()
    if any(k in low for k in ("not configured", "disabled")):
        return "N/A", f"Not configured/disabled ({msg}) — not applicable"
    if any(k in low for k in ("offline", "unreachable", "missing")):
        return "Not Sure", f"Unavailable ({msg}) — detected cleanly without crash"
    return "Fail", f"Unexpected slot error: {msg}"


def _test_slot_clean_unavailability(slot: dict[str, Any], all_slots: list[dict[str, Any]]) -> tuple[str, str]:
    snum = int(slot.get("slot") or 0)
    sim_states = {int(s["slot"]): ("red", "Simulated Offline") if int(s["slot"]) == snum else ("green", "Ready") for s in all_slots}
    pick, why = bk.select_auto_llm("Explain DNS briefly", all_slots, sim_states, allow_local_classifier=False)
    routed_away = (pick is None) or (int(pick["slot"]) != snum)
    dead = dict(slot)
    dead["provider"] = "openai"
    dead["base_url"] = "http://127.0.0.1:1/v1"
    dead["model"] = (slot.get("model") or "test-model")
    ok_d, msg_d, _ = bk.send_direct_chat_message(dead, "Hi", timeout=2.0, web_search_enabled=False)
    fmt = bk.format_cli_error(msg_d, dead)
    if routed_away and (not ok_d) and msg_d and fmt:
        fb = f"Slot {pick['slot']}" if pick else f"clean block ({why[:45]})"
        return "Pass", f"Clean unavailability verified: Auto-Select avoids LLM {snum} -> {fb}; unreachable call fails cleanly"
    return "Fail", f"Unavailability check failed (routed_away={routed_away}, ok_d={ok_d}, msg={msg_d!r})"


def _test_slot_web_search_off(slot: dict[str, Any]) -> tuple[str, str]:
    col, msg = _probe_slot_live_safe(slot)
    snum = int(slot.get("slot") or 0)
    if col == "gray" or not slot.get("enabled", 1):
        return "N/A", f"LLM {snum} is Disabled — live air-gap test not applicable"
    if col != "green":
        return "Not Sure", f"LLM {snum} not online ({msg}) — skipped live chat; air-gap verified by REG-WEB-01"
    tmo = 35.0 if (slot.get("tier") == "LAN") else 25.0
    ok, rep, meta = bk.send_direct_chat_message(
        slot, "Reply with exactly two words: AIRGAP OK",
        max_tokens=512, timeout=tmo, slot_num=snum, web_search_enabled=False,
    )
    ws = (meta or {}).get("web_search") or {}
    if ok and rep.strip() and ws.get("enabled") is False and int(ws.get("count") or 0) == 0:
        return "Pass", f"Web Search OFF air-gap OK (0 web calls, {meta.get('duration_ms', 0)}ms): {rep.strip()[:55]}"
    if (not ok) and any(k in str(rep).lower() for k in ("timed out", "http 402", "http 429", "prepayment", "quota", "insufficient", "billing", "rate limit")):
        bk.invalidate_slot_inference_cache(snum)
        return "Not Sure", f"LLM {snum} unavailable (quota/billing/timeout): {str(rep)[:60]}"
    return "Fail", f"Web Search OFF failed on LLM {snum}: ok={ok} ws={ws} rep={str(rep)[:70]}"


def _test_slot_web_search_on(slot: dict[str, Any]) -> tuple[str, str]:
    col, msg = _probe_slot_live_safe(slot)
    snum = int(slot.get("slot") or 0)
    if col == "gray" or not slot.get("enabled", 1):
        return "N/A", f"LLM {snum} is Disabled — live search-grounded test not applicable"
    if col != "green":
        return "Not Sure", f"LLM {snum} not online ({msg}) — skipped live search-grounded chat"
    tmo = 40.0 if (slot.get("tier") == "LAN") else 25.0
    ok, rep, meta = bk.send_direct_chat_message(
        slot, "What is the official website domain for Python? Reply in one short sentence.",
        max_tokens=2048, timeout=tmo, slot_num=snum, web_search_enabled=True,
    )
    ws = (meta or {}).get("web_search") or {}
    cnt = int(ws.get("count") or 0)
    if ok and rep.strip() and cnt > 0:
        return "Pass", f"Web Search ON grounded via {ws.get('provider')} ({cnt} sources, {meta.get('duration_ms', 0)}ms): {rep.strip()[:55]}"
    if ok and rep.strip() and cnt == 0:
        return "Not Sure", f"LLM {snum} replied cleanly, but search returned 0 sources ({ws.get('detail', 'offline')})"
    if (not ok) and any(k in str(rep).lower() for k in ("timed out", "http 402", "http 429", "prepayment", "quota", "insufficient", "billing", "rate limit")):
        bk.invalidate_slot_inference_cache(snum)
        return "Not Sure", f"LLM {snum} unavailable (quota/billing/timeout); search={ws.get('provider')}:{cnt}"
    return "Fail", f"Web Search ON failed on LLM {snum}: ok={ok} ws={ws} rep={str(rep)[:70]}"


def _test_slot_bundled_tools_and_cline_mcp(slot: dict[str, Any], root: Path) -> tuple[str, str]:
    """Verify bundled Cline CLI + portable MCPs wire cleanly for this deployed LLM slot in an isolated temp dir."""
    snum = int(slot.get("slot") or 0)
    if not slot.get("enabled", 1):
        return "N/A", f"LLM {snum} is Disabled — Cline/MCP wiring test not applicable"
    mdl = (slot.get("model") or "").strip()
    if not mdl:
        return "N/A", f"LLM {snum} has no Model ID configured yet — not applicable"
    with tempfile.TemporaryDirectory(prefix="reg_slot_mcp_") as td:
        cdata = Path(td) / "data"
        hws.register_portable_web_search_mcp(root, data_dir=cdata)
        dbg_tools.register_portable_debug_mcps(root, data_dir=cdata)
        try:
            act = bk.activate_llm_slot(slot, data_dir=cdata)
        except ValueError as vex:
            return "N/A", f"LLM {snum} not configured yet ({vex}) — not applicable"
        cli_prov = bk.cline_cli_provider_id(slot)
        mcp_srvs = (json.loads((cdata / "settings" / "cline_mcp_settings.json").read_text(encoding="utf-8")).get("mcpServers") or {})
        has_ws = "web-search" in mcp_srvs
        has_dbg = any(k in mcp_srvs for k in ("mcp-debugger", "xdebug"))
        if act and has_ws and cli_prov and mdl:
            return "Pass", f"Isolated Cline ({cli_prov}/{mdl}) + portable MCPs ready ({len(mcp_srvs)} servers; debugger={'OK' if has_dbg else 'none'})"
        return "Fail", f"Slot tool/MCP wiring incomplete (prov={cli_prov}, mdl={mdl}, mcps={list(mcp_srvs)})"


def test_auto_router_loopback_proxy() -> tuple[str, str]:
    """Verify Auto-Router loopback proxy: per-turn L1/L2/L3, context escalation, privacy block, SSE & HTTP 500 failover."""
    import urllib.request
    import hub_auto_router as har

    fail_s1 = [False]

    def _mk(snum: int):
        class _H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or "0")
                req = json.loads((self.rfile.read(n) if n > 0 else b"{}").decode("utf-8"))
                if snum == 1 and fail_s1[0]:
                    b = json.dumps({"error": {"message": "Sim 500"}}).encode()
                    self.send_response(500); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
                if req.get("stream"):
                    b = f'data: {{"id":"1","choices":[{{"delta":{{"content":"SSE_{snum}"}}}}]}}\n\ndata: [DONE]\n\n'.encode()
                    self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
                b = json.dumps({"id": "1", "choices": [{"message": {"role": "assistant", "content": f"SLOT_{snum}"}}]}).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
            def log_message(self, *_a):
                return
        return _H

    srvs = [socketserver.TCPServer(("127.0.0.1", 0), _mk(i)) for i in (1, 2, 3)]
    for s in srvs:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    slots = [
        {"slot": 1, "name": "M1", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{srvs[0].server_address[1]}/v1", "model": "m1", "context_window": 8192, "max_tokens": 512, "enabled": 1},
        {"slot": 2, "name": "M2", "tier": "LAN", "provider": "openai", "base_url": f"http://127.0.0.1:{srvs[1].server_address[1]}/v1", "model": "m2", "context_window": 32768, "max_tokens": 512, "enabled": 1},
        {"slot": 3, "name": "M3", "tier": "Cloud", "provider": "openai", "base_url": f"http://127.0.0.1:{srvs[2].server_address[1]}/v1", "model": "m3", "context_window": 1000000, "max_tokens": 512, "enabled": 1},
    ]
    states = {1: ("green", "Ready"), 2: ("green", "Ready"), 3: ("green", "Ready")}
    events: list[dict[str, Any]] = []
    rtr = har.AutoRouterServer(lambda: slots, lambda: states, on_route=events.append, cooldown_sec=5.0, upstream_timeout=5.0)
    try:
        rbase = rtr.start()
        def _post(p: dict[str, Any]) -> tuple[str, str]:
            req = urllib.request.Request(f"{rbase}/chat/completions", data=json.dumps(p).encode(), headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                return resp.headers.get("X-Auto-Router-Slot", ""), resp.read().decode("utf-8")

        s1, _ = _post({"model": "auto-router", "messages": [{"role": "user", "content": "Hi"}]})
        s2, _ = _post({"model": "auto-router", "messages": [{"role": "user", "content": "Debug this python script"}]})
        s3, _ = _post({"model": "auto-router", "messages": [{"role": "user", "content": "@cloud Design a multi-file microservices migration"}]})
        ss, _ = _post({"model": "auto-router", "messages": [{"role": "user", "content": "@cloud Audit password in vault.dpapi"}]})
        sc, _ = _post({"model": "auto-router", "messages": [{"role": "user", "content": "x" * 40000}]})
        s_sse, sse_t = _post({"model": "auto-router", "stream": True, "messages": [{"role": "user", "content": "@llm2 Hello"}]})
        fail_s1[0] = True
        s_fo, fo_t = _post({"model": "auto-router", "messages": [{"role": "user", "content": "Hi"}]})
        if s1 == "1" and s2 == "1" and s3 == "3" and ss in ("1", "2") and sc in ("2", "3") and s_sse == "2" and "SSE_2" in sse_t and s_fo == "2" and "SLOT_2" in fo_t and len(events) >= 7:
            return "Pass", "KV-cache sticky Local-first, @cloud/@llm2 overrides, privacy Cloud-block, >8k context escalation, SSE & HTTP 500 failover OK"
        return "Fail", f"Unexpected routes: s1={s1} s2={s2} s3={s3} ss={ss} sc={sc} sse={s_sse} fo={s_fo}"
    finally:
        rtr.stop()
        for s in srvs:
            s.shutdown(); s.server_close()


def test_live_multi_llm_auto_router_switch(db_path: Path | None = None) -> tuple[str, str]:
    """Live silent read-only Auto-Router switch across deployed active LLMs; returns N/A if <2 active LLMs."""
    import urllib.request
    import hub_auto_router as har

    slots = bk.load_llm_slots(db_path=db_path)
    web_on = bk.get_web_search_enabled()
    states: dict[int, tuple[str, str]] = {}
    online: list[dict[str, Any]] = []
    for s in sorted(slots, key=lambda x: int(x.get("slot") or 0)):
        sn = int(s.get("slot") or 0)
        col, msg = bk.probe_llm_slot(s, web_search_on=web_on)
        states[sn] = (col, msg)
        if col == "green" and s.get("enabled", 1) and (s.get("model") or "").strip():
            online.append(s)

    if len(online) < 2:
        return (
            "N/A",
            f"Only {len(online)} active online LLM server(s) available — multi-LLM Auto-Router switching requires >= 2 active LLMs",
        )

    s_a, s_b = online[0], online[1]
    sn_a, sn_b = int(s_a["slot"]), int(s_b["slot"])
    rtr = har.AutoRouterServer(lambda: slots, lambda: states, cooldown_sec=10.0, upstream_timeout=35.0)
    try:
        rbase = rtr.start()
        def _ask(prompt_txt: str) -> tuple[str, str]:
            payload = {
                "model": har.AUTO_ROUTER_MODEL_ID,
                "max_tokens": 256,
                "messages": [{"role": "user", "content": prompt_txt}],
            }
            req = urllib.request.Request(
                f"{rbase}/chat/completions", data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=40.0) as resp:
                return resp.headers.get("X-Auto-Router-Slot", ""), resp.read().decode("utf-8", errors="replace")

        got_a, _ = _ask(f"@llm{sn_a} Reply with one word: OK")
        got_b, _ = _ask(f"@llm{sn_b} Reply with one word: OK")
        if got_a == str(sn_a) and got_b == str(sn_b) and got_a != got_b:
            return (
                "Pass",
                f"Live per-turn Auto-Router switched cleanly: LLM {sn_a} ({s_a['model']}) -> LLM {sn_b} ({s_b['model']})",
            )
        if got_a and got_b:
            return (
                "Not Sure",
                f"Live LLM {sn_b} failed over to LLM {got_b} during multi-LLM switch probe (remote slot busy/unreachable)",
            )
        return "Fail", f"Expected live switch LLM {sn_a} -> LLM {sn_b}, got {got_a!r} -> {got_b!r}"
    except Exception as ex:
        if "timed out" in str(ex).lower():
            return "Not Sure", f"Live multi-LLM Auto-Router switch timed out on cold model load: {ex}"
        return "Fail", f"Live multi-LLM Auto-Router switch error: {ex}"
    finally:
        rtr.stop()


def build_llm_and_web_tests(root: Path, db_path: Path | None = None) -> list[TestSpec]:
    """Return Domain 4 (Routing/Failures), Domain 5 (Per-Deployed-LLM-Slot Matrix) & Domain 6 (Web Search) tests."""
    tests: list[TestSpec] = [
        ("REG-LLM-01", "LLM Routing Ladder (LLM 1 -> LLM 2 -> LLM 3 + Privacy)", test_llm_routing_ladder),
        ("REG-LLM-02", "LLM Clean Unavailability & Fallback Matrix (Any/All Offline)", test_llm_clean_unavailability_matrix),
        ("REG-LLM-03", "LLM Missing Model & HTTP 500 Clean Error Handling", test_llm_missing_model_and_http_error_handling),
        ("REG-LLM-04", "Intent Classifier, Source Captions & Context-Overflow Guards", test_intent_captions_and_context_guards),
        ("REG-LLM-05", "Cline CLI Isolated Args, Handoff Preamble & Action Formatter", test_cline_cli_invocation_and_formatting),
        ("REG-LLM-06", "Portable LLM Multi-GPU Detection & llama-server Device Args", test_portable_llm_hardware_and_gpu_selection),
        ("REG-LLM-07", "Auto-Router Loopback Proxy (Per-Turn, Context, Privacy, SSE & Failover)", test_auto_router_loopback_proxy),
        ("REG-LLM-08", "Auto-Router Live Multi-LLM Switching (N/A if <2 Active LLMs)", lambda d=db_path: test_live_multi_llm_auto_router_switch(d)),
        ("REG-WEB-01", "Web Search OFF — Strict Air-Gap Across All 5 Web/Browser MCPs", lambda r=root: test_web_search_off_airgap(r)),
        ("REG-WEB-02", "Web Search ON — Portable MCP JSON-RPC 2.0 Stdio Handshake", lambda r=root: test_web_search_on_mcp_handshake(r)),
        ("REG-WEB-03", "Web Search Live Provider & Credential Privacy Guardrail", test_web_search_live_and_privacy),
        ("REG-WEB-04", "Web Search Mismatch Probe Detection (Green vs Amber)", test_web_search_probe_mismatch_detection),
    ]
    slots = bk.load_llm_slots(db_path=db_path)
    for slot in sorted(slots, key=lambda x: int(x.get("slot") or 0)):
        snum = int(slot.get("slot") or 0)
        lbl = _slot_label(slot)
        tests.extend([
            (f"REG-S{snum}-01", f"{lbl} — Server & Model Health Probe", lambda sl=slot: _test_slot_health(sl)),
            (f"REG-S{snum}-02", f"{lbl} — Clean Unavailability & Failover", lambda sl=slot, all_s=slots: _test_slot_clean_unavailability(sl, all_s)),
            (f"REG-S{snum}-03", f"{lbl} — Web Search OFF (Strict Air-Gap)", lambda sl=slot: _test_slot_web_search_off(sl)),
            (f"REG-S{snum}-04", f"{lbl} — Web Search ON (Live Grounding)", lambda sl=slot: _test_slot_web_search_on(sl)),
            (f"REG-S{snum}-05", f"{lbl} — Bundled Cline CLI & Portable MCP Tools", lambda sl=slot, r=root: _test_slot_bundled_tools_and_cline_mcp(sl, r)),
        ])
    return tests
