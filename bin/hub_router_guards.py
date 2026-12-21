"""Anti-Token-Burn Guards & Native Ollama /api/chat Context Bridge for Auto-Router.

Pure-stdlib helpers keeping hub_auto_router.py concise:
  - StreamLoopGuard: live streaming repetition & runaway-thinking circuit breaker
  - detect_stuck_tool_loop / inject_loop_breaker_hint: stops repeated identical tool loops
  - apply_cloud_spend_hygiene: Cloud max_tokens cap & stale >65k tool-dump trimming
  - Native Ollama POST /api/chat translator with sticky options.num_ctx up to 131,072
"""

from __future__ import annotations

import http.client
import json
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any

OLLAMA_DEFAULT_MAX_CTX = 131072
OLLAMA_CTX_TIERS: tuple[int, ...] = (32768, 65536, 98304, 131072)

_WS_RE = re.compile(r"\s+")
_SENTENCE_SPLIT_RE = re.compile(r"(?:[.!?\n]+)\s*")
_WORD_RE = re.compile(r"[a-z0-9_]{3,}")
_HESITATION_RE = re.compile(
    r"\b(?:wait,?\s+let\s+me|actually,?\s+wait|hold\s+on|let's\s+re-?check|let\s+me\s+re-?read|wait\s+a\s+second|hmm,?\s+wait)\b",
    re.I,
)


class StreamLoopGuard:
    """Real-time streaming loop detector. Never stops on timeout alone; inspects thinking at timeout checkpoints."""

    def __init__(
        self,
        *,
        is_cloud: bool = False,
        max_think_chars: int | None = None,
        max_think_sec: float | None = None,
        repeat_threshold: int = 4,
    ) -> None:
        self.is_cloud = bool(is_cloud)
        self.max_think_chars = int(max_think_chars if max_think_chars is not None else (20000 if is_cloud else 36000))
        self.max_think_sec = float(max_think_sec if max_think_sec is not None else (90.0 if is_cloud else 150.0))
        self.repeat_threshold = max(3, int(repeat_threshold))
        self._start_t = time.monotonic()
        self._next_check_t = self._start_t + self.max_think_sec
        self._think_chars = 0
        self._saw_answer_or_tool = False
        self._think_buf = ""
        self._content_buf = ""
        self.tripped = False
        self.reason = ""
        self.excerpt = ""

    def start_clock(self, now: float | None = None) -> None:
        """Reset reasoning checkpoint clock when first real model token arrives (excludes cold load & prefill)."""
        t_now = time.monotonic() if now is None else float(now)
        self._start_t = t_now
        self._next_check_t = t_now + self.max_think_sec

    def snooze(self, now: float | None = None) -> None:
        """Resume streaming after user declines intervention; clear current loop buffer & advance checkpoint."""
        t_now = time.monotonic() if now is None else float(now)
        self.tripped = False
        self.reason = ""
        self.excerpt = ""
        self._think_buf = ""
        self._content_buf = ""
        self._next_check_t = t_now + self.max_think_sec

    def _has_repetition_loop(self, buf: str, *, threshold: int | None = None) -> tuple[str, str]:
        thr = self.repeat_threshold if threshold is None else max(3, int(threshold))
        tail = buf[-3600:]
        if len(tail) < 220:
            return "", ""
        clauses = [_WS_RE.sub(" ", c).strip() for c in _SENTENCE_SPLIT_RE.split(tail)]
        counts: dict[str, int] = {}
        for raw_c in clauses:
            c = raw_c.lower()
            if len(c) < 28:
                continue
            key = c[:120]
            counts[key] = counts.get(key, 0) + 1
            if counts[key] >= thr:
                return f"repeated phrase {counts[key]}x", raw_c[:140]
        norm = _WS_RE.sub(" ", tail).strip().lower()
        if len(norm) >= 240:
            seen: dict[str, int] = {}
            for i in range(0, len(norm) - 48, 16):
                w = norm[i:i + 48]
                seen[w] = seen.get(w, 0) + 1
                if seen[w] >= thr + 1:
                    return f"repetitive text loop ({seen[w]}x)", w
        return "", ""

    def _diagnose_thinking_loop(self, buf: str) -> tuple[str, str]:
        """Deep check run at timeout expiry to distinguish genuine long reasoning from circular/stuck thinking."""
        rep, exc = self._has_repetition_loop(buf, threshold=max(3, self.repeat_threshold - 1))
        if rep:
            return rep, exc
        tail = buf[-6000:]
        words = _WORD_RE.findall(tail.lower())
        if len(words) < 120:
            return "", ""
        # 1) High 4-gram recycling across recent thinking indicates circular thought loops
        grams = [tuple(words[i:i + 4]) for i in range(len(words) - 3)]
        if len(grams) >= 80:
            dup_ratio = 1.0 - (len(set(grams)) / float(len(grams)))
            if dup_ratio >= 0.45:
                return f"circular reasoning ({int(dup_ratio * 100)}% recycled phrases)", tail[-180:].strip()
        # 2) Low novelty + repeated self-interrupt hesitation in recent half vs prior half
        mid = len(words) // 2
        prev_vocab = set(words[:mid])
        recent_words = words[mid:]
        recent_unique = set(recent_words)
        if recent_unique:
            novel_ratio = len(recent_unique - prev_vocab) / float(len(recent_unique))
            hes_hits = len(_HESITATION_RE.findall(tail[-2500:]))
            if novel_ratio < 0.20 and (hes_hits >= 4 or len(recent_words) >= 180):
                return f"stalled thinking loop (only {int(novel_ratio * 100)}% new concepts)", tail[-180:].strip()
        return "", ""

    def feed(
        self,
        *,
        thinking: str = "",
        content: str = "",
        has_tool_call: bool = False,
        now: float | None = None,
    ) -> tuple[bool, str]:
        """Inspect a streamed chunk. Only triggers when repetition or a timeout-verified thinking loop is detected."""
        if self.tripped:
            return True, self.reason
        t_now = time.monotonic() if now is None else float(now)
        if has_tool_call:
            self._saw_answer_or_tool = True
            return False, ""
        if thinking:
            self._think_chars += len(thinking)
            self._think_buf = (self._think_buf + thinking)[-8000:]
            rep, exc = self._has_repetition_loop(self._think_buf)
            if rep:
                self.tripped, self.reason, self.excerpt = True, f"thought loop detected ({rep})", exc
                return True, self.reason
            if (not self._saw_answer_or_tool) and (t_now >= self._next_check_t):
                # Timeout checkpoint reached: examine thinking — ONLY trigger if actually looping!
                elapsed = max(1, int(t_now - self._start_t))
                diag, exc2 = self._diagnose_thinking_loop(self._think_buf)
                if diag:
                    self.tripped = True
                    self.reason = f"thinking loop detected after {elapsed}s ({diag})"
                    self.excerpt = exc2
                    return True, self.reason
                # Genuine non-looping reasoning: allow LLM to continue and schedule next inspection
                self._next_check_t = t_now + self.max_think_sec
        if content:
            self._saw_answer_or_tool = True
            self._content_buf = (self._content_buf + content)[-4000:]
            rep, exc = self._has_repetition_loop(self._content_buf)
            if rep:
                self.tripped, self.reason, self.excerpt = True, f"output repetition loop detected ({rep})", exc
                return True, self.reason
        return False, ""


def detect_stuck_tool_loop(body: dict[str, Any]) -> tuple[int, str]:
    """Count trailing consecutive assistant turns making the exact same tool call(s) & arguments."""
    msgs = body.get("messages")
    if not isinstance(msgs, list):
        return 0, ""
    sigs: list[tuple[str, str]] = []
    for m in msgs:
        if not isinstance(m, dict) or m.get("role") != "assistant":
            continue
        tcs = m.get("tool_calls")
        if not isinstance(tcs, list) or not tcs:
            sigs.clear()
            continue
        parts: list[str] = []
        first_name = ""
        for tc in tcs:
            if not isinstance(tc, dict):
                continue
            fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
            name = str(fn.get("name") or "").strip()
            args = fn.get("arguments")
            args_s = json.dumps(args, sort_keys=True, ensure_ascii=False) if isinstance(args, dict) else _WS_RE.sub(" ", str(args or "")).strip()
            if name:
                if not first_name:
                    first_name = name
                parts.append(f"{name}:{args_s}")
        if not parts:
            sigs.clear()
            continue
        sigs.append((first_name, "|".join(parts)))
    if not sigs:
        return 0, ""
    last_name, last_sig = sigs[-1]
    run = 0
    for _nm, sg in reversed(sigs):
        if sg == last_sig:
            run += 1
        else:
            break
    return run, last_name


def inject_loop_breaker_hint(body: dict[str, Any], tool_name: str, repeat_count: int) -> dict[str, Any]:
    """Append a concise steering note so a looping model changes approach instead of burning tokens."""
    msgs = list(body.get("messages") or [])
    msgs.append({
        "role": "user",
        "content": (
            f"[System Guard: You called '{tool_name}' with identical arguments {repeat_count} times in a row "
            "with no progress. Do NOT repeat the same call again—change strategy, summarize what you have, "
            "or ask the user for clarification.]"
        ),
    })
    return dict(body, messages=msgs)


def apply_cloud_spend_hygiene(
    body: dict[str, Any],
    *,
    est_tokens_fn,
    trim_fn,
    stale_tool_threshold_tokens: int = 65536,
    max_output_tokens: int = 16384,
) -> tuple[dict[str, Any], str]:
    """Enforce output cap & trim stale (>65k tok) older tool dumps before billing a paid Cloud slot."""
    out = dict(body)
    notes: list[str] = []
    for k in ("max_tokens", "max_completion_tokens"):
        val = out.get(k)
        if val is not None:
            try:
                if int(val) > max_output_tokens:
                    out[k] = int(max_output_tokens)
                    notes.append(f"capped {k}={max_output_tokens}")
            except Exception:
                pass
    if "max_tokens" not in out and "max_completion_tokens" not in out:
        out["max_tokens"] = int(max_output_tokens)

    before = int(est_tokens_fn(out))
    if before > int(stale_tool_threshold_tokens):
        raw_msgs = out.get("messages")
        if isinstance(raw_msgs, list) and len(raw_msgs) > 4:
            msgs = [dict(m) if isinstance(m, dict) else m for m in raw_msgs]
            tool_idxs = [i for i, m in enumerate(msgs) if isinstance(m, dict) and m.get("role") == "tool"]
            protected = set(tool_idxs[-2:])
            trimmed = 0
            for i in tool_idxs:
                if i in protected:
                    continue
                c = msgs[i].get("content")
                txt = c if isinstance(c, str) else (
                    "\n".join(str(p.get("text") or "") for p in c if isinstance(p, dict)) if isinstance(c, list) else ""
                )
                if len(txt) > 1600:
                    nt = trim_fn(txt, 1600, "stale cloud tool output")
                    msgs[i]["content"] = [{"type": "text", "text": nt}] if isinstance(c, list) else nt
                    trimmed += 1
            if trimmed:
                out["messages"] = msgs
                after = int(est_tokens_fn(out))
                notes.append(f"trimmed {trimmed} stale tool dump(s) ({before:,}→{after:,} tok)")
    return out, "; ".join(notes)


def pick_next_ollama_ctx(
    current_ctx: int,
    required_tokens: int,
    *,
    model_max_ctx: int = 0,
    ceiling_cap: int = OLLAMA_DEFAULT_MAX_CTX,
) -> int:
    """Choose the next safe Ollama num_ctx tier (32k -> 64k -> 96k -> 131k), capped by ceiling & model limit."""
    eff_cap = int(ceiling_cap or OLLAMA_DEFAULT_MAX_CTX)
    if int(model_max_ctx or 0) > 0:
        eff_cap = min(eff_cap, int(model_max_ctx))
    need = int(max(int(required_tokens or 0), int(current_ctx or 0) + 1) * 1.25)
    for tier in OLLAMA_CTX_TIERS:
        if tier > int(current_ctx or 0) and tier <= eff_cap and tier >= need:
            return tier
    if eff_cap > int(current_ctx or 0):
        return eff_cap
    return 0


def build_ollama_chat_payload(
    body: dict[str, Any],
    model_id: str,
    *,
    num_ctx: int,
    keep_alive: str = "10m",
) -> dict[str, Any]:
    """Translate an OpenAI /v1/chat/completions body into native Ollama POST /api/chat with options.num_ctx."""
    o_msgs: list[dict[str, Any]] = []
    for m in (body.get("messages") or []):
        if not isinstance(m, dict):
            continue
        role = "system" if str(m.get("role") or "user") == "developer" else str(m.get("role") or "user")
        content = m.get("content")
        if isinstance(content, list):
            txt = "\n".join(str(p.get("text") or p.get("content") or "") for p in content if isinstance(p, dict))
        else:
            txt = "" if content is None else str(content)
        om: dict[str, Any] = {"role": role, "content": txt}
        if role == "assistant" and isinstance(m.get("tool_calls"), list):
            o_tcs = []
            for tc in m["tool_calls"]:
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
                raw_args = fn.get("arguments")
                if isinstance(raw_args, str):
                    try:
                        parsed_args = json.loads(raw_args) if raw_args.strip() else {}
                    except Exception:
                        parsed_args = {}
                else:
                    parsed_args = raw_args if isinstance(raw_args, dict) else {}
                o_tcs.append({
                    "id": str(tc.get("id") or ""),
                    "type": "function",
                    "function": {"name": str(fn.get("name") or ""), "arguments": parsed_args},
                })
            if o_tcs:
                om["tool_calls"] = o_tcs
        if role == "tool" and m.get("name"):
            om["tool_name"] = str(m["name"])
        o_msgs.append(om)

    opts: dict[str, Any] = {"num_ctx": int(num_ctx)}
    if body.get("max_tokens") or body.get("max_completion_tokens"):
        try:
            opts["num_predict"] = int(body.get("max_tokens") or body.get("max_completion_tokens"))
        except Exception:
            pass
    if body.get("temperature") is not None:
        opts["temperature"] = float(body["temperature"])
    if body.get("top_p") is not None:
        opts["top_p"] = float(body["top_p"])
    if body.get("seed") is not None:
        opts["seed"] = int(body["seed"])

    payload: dict[str, Any] = {
        "model": model_id,
        "messages": o_msgs,
        "stream": bool(body.get("stream")),
        "options": opts,
        "keep_alive": keep_alive,
    }
    if isinstance(body.get("tools"), list) and body["tools"]:
        payload["tools"] = body["tools"]
    return payload


def open_ollama_chat_request(
    base_url: str,
    payload: dict[str, Any],
    api_key: str = "",
    *,
    timeout: float = 300.0,
    connect_timeout: float = 8.0,
) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
    """Open streaming-capable HTTP/HTTPS POST /api/chat against an Ollama server."""
    parsed = urllib.parse.urlparse(base_url)
    host = parsed.hostname or "127.0.0.1"
    is_https = parsed.scheme.lower() == "https"
    port = parsed.port or (443 if is_https else 11434)
    conn: http.client.HTTPConnection = (
        http.client.HTTPSConnection(host, port, timeout=min(connect_timeout, timeout))
        if is_https
        else http.client.HTTPConnection(host, port, timeout=min(connect_timeout, timeout))
    )
    conn.connect()
    if conn.sock is not None:
        conn.sock.settimeout(timeout)
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/x-ndjson, application/json", "Content-Length": str(len(raw))}
    if api_key and api_key.lower() not in ("none", "ollama"):
        headers["Authorization"] = f"Bearer {api_key}"
    conn.request("POST", "/api/chat", body=raw, headers=headers)
    return conn, conn.getresponse()


def ollama_chunk_to_openai_sse(chunk: dict[str, Any], model_id: str, req_id: str, tc_counter: list[int]) -> dict[str, Any]:
    """Convert one Ollama /api/chat NDJSON object into an OpenAI chat.completion.chunk dict."""
    msg = chunk.get("message") if isinstance(chunk.get("message"), dict) else {}
    delta: dict[str, Any] = {}
    if msg.get("thinking"):
        delta["reasoning_content"] = str(msg["thinking"])
    if msg.get("content"):
        delta["content"] = str(msg["content"])
    tcs = msg.get("tool_calls")
    if isinstance(tcs, list) and tcs:
        oai_tcs = []
        for tc in tcs:
            if not isinstance(tc, dict):
                continue
            fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
            idx = tc_counter[0]
            tc_counter[0] += 1
            args = fn.get("arguments")
            args_s = json.dumps(args, ensure_ascii=False) if not isinstance(args, str) else args
            oai_tcs.append({
                "index": idx,
                "id": str(tc.get("id") or f"call_oll_{idx}"),
                "type": "function",
                "function": {"name": str(fn.get("name") or ""), "arguments": args_s},
            })
        if oai_tcs:
            delta["tool_calls"] = oai_tcs
    done = bool(chunk.get("done"))
    finish = ("tool_calls" if tc_counter[0] > 0 else str(chunk.get("done_reason") or "stop")) if done else None
    out: dict[str, Any] = {
        "id": req_id, "object": "chat.completion.chunk", "created": int(time.time()),
        "model": model_id, "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    if done and (chunk.get("prompt_eval_count") or chunk.get("eval_count")):
        p_t, c_t = int(chunk.get("prompt_eval_count") or 0), int(chunk.get("eval_count") or 0)
        out["usage"] = {"prompt_tokens": p_t, "completion_tokens": c_t, "total_tokens": p_t + c_t}
    return out


def ollama_response_to_openai_json(doc: dict[str, Any], model_id: str, req_id: str) -> bytes:
    """Convert a non-streaming Ollama /api/chat JSON response to OpenAI chat.completion JSON bytes."""
    msg = doc.get("message") if isinstance(doc.get("message"), dict) else {}
    oai_msg: dict[str, Any] = {"role": "assistant", "content": str(msg.get("content") or "")}
    if msg.get("thinking"):
        oai_msg["reasoning_content"] = str(msg["thinking"])
    tcs = msg.get("tool_calls")
    if isinstance(tcs, list) and tcs:
        oai_msg["tool_calls"] = [
            {
                "id": str(tc.get("id") or f"call_oll_{idx}"),
                "type": "function",
                "function": {
                    "name": str((tc.get("function") or {}).get("name") or ""),
                    "arguments": (
                        json.dumps((tc.get("function") or {}).get("arguments"), ensure_ascii=False)
                        if not isinstance((tc.get("function") or {}).get("arguments"), str)
                        else (tc.get("function") or {}).get("arguments")
                    ),
                },
            }
            for idx, tc in enumerate(tcs) if isinstance(tc, dict)
        ]
    finish = "tool_calls" if oai_msg.get("tool_calls") else str(doc.get("done_reason") or "stop")
    p_t, c_t = int(doc.get("prompt_eval_count") or 0), int(doc.get("eval_count") or 0)
    out = {
        "id": req_id, "object": "chat.completion", "created": int(time.time()), "model": model_id,
        "choices": [{"index": 0, "message": oai_msg, "finish_reason": finish}],
        "usage": {"prompt_tokens": p_t, "completion_tokens": c_t, "total_tokens": p_t + c_t},
    }
    return json.dumps(out, ensure_ascii=False).encode("utf-8")



_MODE_NOTICE_RE = re.compile(r"(?i)<mode_notice>(.*?)</mode_notice>", re.S)
_USER_INPUT_MODE_RE = re.compile(r'(?i)<user_input\b[^>]*\bmode=["\'](act|plan|yolo)["\']')
_MULTI_AGENT_TOOL_NAMES = frozenset({"spawn_agent", "ux_verifier"})
_MULTI_AGENT_INTENT_RE = re.compile(r"(?i)\b(?:team_[a-z0-9_]*|spawn_agent|ux_verifier|sub[- ]?agents?|multi[- ]?agent)\b")
_WRITE_TOOL_NAMES = frozenset({
    "editor", "write_file", "write_to_file", "replace_in_file", "edit_block", "create_file",
    "desktop-commander__write_file", "desktop-commander__edit_block",
})
_CMD_TOOL_NAMES = frozenset({"run_commands", "execute_command", "desktop-commander__start_process"})


def _content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(p.get("text") or p.get("content") or "") for p in content if isinstance(p, dict))
    return ""


def prune_unused_local_tools(body: dict[str, Any], *, is_cloud: bool = False) -> tuple[dict[str, Any], int]:
    """Drop unused multi-agent tools (team_*, spawn_agent, ux_verifier) on Local/LAN slots to save ~4-5k tok/turn."""
    if is_cloud:
        return body, 0
    tools = body.get("tools")
    if not isinstance(tools, list) or not tools:
        return body, 0
    user_blob = "\n".join(
        _content_to_text(m.get("content"))
        for m in (body.get("messages") or [])
        if isinstance(m, dict) and m.get("role") == "user"
    )
    if _MULTI_AGENT_INTENT_RE.search(user_blob):
        return body, 0
    kept: list[Any] = []
    removed = 0
    for item in tools:
        fn_name = str(((item.get("function") or {}).get("name") if isinstance(item, dict) else "") or "").strip().lower()
        if fn_name and (fn_name in _MULTI_AGENT_TOOL_NAMES or fn_name.startswith("team_")):
            removed += 1
            continue
        kept.append(item)
    if not removed:
        return body, 0
    return dict(body, tools=kept), removed


def detect_latest_session_mode(msgs: list[Any]) -> str:
    """Return latest 'act' or 'plan' mode found in <mode_notice> or <user_input mode='...'> markers."""
    mode = ""
    for m in msgs:
        if not isinstance(m, dict):
            continue
        txt = _content_to_text(m.get("content"))
        if not txt:
            continue
        for mm in _MODE_NOTICE_RE.finditer(txt):
            bl = mm.group(1).lower()
            if "to act" in bl or "act mode" in bl:
                mode = "act"
            elif "to plan" in bl or "plan mode" in bl:
                mode = "plan"
        for um in _USER_INPUT_MODE_RE.finditer(txt):
            mode = "act" if um.group(1).lower() in ("act", "yolo") else "plan"
    return mode




def extract_folded_digest(
    middle: list[Any],
    head_msgs: list[Any],
    *,
    strip_thinking_fn=None,
    redact_fn=None,
) -> str:
    """Build a compact, deterministic state digest for folded history (zero volatile counters -> KV-cache stable)."""
    latest_mode = detect_latest_session_mode(middle)
    head_text = "\n".join(_content_to_text(m.get("content")) for m in head_msgs if isinstance(m, dict))
    files_touched: list[str] = []
    seen_files: set[str] = set()
    cmds_run: list[str] = []
    tnames: list[str] = []
    last_note = ""

    for mm in middle:
        if not isinstance(mm, dict) or mm.get("role") != "assistant":
            continue
        txt = _content_to_text(mm.get("content"))
        if callable(strip_thinking_fn):
            txt = strip_thinking_fn(txt)
        txt = _WS_RE.sub(" ", txt).strip()
        if txt:
            last_note = txt[:220]
        for tc in (mm.get("tool_calls") or []):
            if not isinstance(tc, dict):
                continue
            fn = tc.get("function") or {}
            fname = str(fn.get("name") or "").strip()
            if fname and fname not in tnames:
                tnames.append(fname)
            raw_args = fn.get("arguments")
            args_obj: dict[str, Any] = {}
            if isinstance(raw_args, dict):
                args_obj = raw_args
            elif isinstance(raw_args, str) and raw_args.strip().startswith("{"):
                try:
                    p = json.loads(raw_args)
                    if isinstance(p, dict):
                        args_obj = p
                except Exception:
                    pass
            if fname.lower() in _WRITE_TOOL_NAMES:
                fp = str(args_obj.get("path") or args_obj.get("file_path") or "").strip()
                if fp:
                    short_fp = Path(fp).name if len(fp) > 64 else fp
                    if short_fp.lower() not in seen_files:
                        seen_files.add(short_fp.lower())
                        files_touched.append(short_fp)
            elif fname.lower() in _CMD_TOOL_NAMES:
                cv = args_obj.get("commands") or args_obj.get("command") or ""
                cs = "; ".join(str(x) for x in cv if str(x).strip()) if isinstance(cv, list) else str(cv)
                cs = _WS_RE.sub(" ", cs).strip()
                if callable(redact_fn):
                    cs = redact_fn(cs)
                if cs:
                    cmds_run.append(cs[:90])

    lines = ["[Compacted Earlier Session State]"]
    if latest_mode == "act":
        warn = " Supersedes any earlier Plan-mode instruction in the opening prompt." if "plan mode" in head_text.lower() else ""
        lines.append(f"- Active Mode: ACT MODE (implementation allowed).{warn}")
    elif latest_mode == "plan":
        lines.append("- Active Mode: PLAN MODE (explore/plan only; do not edit files until Act mode).")
    if files_touched:
        shown = ", ".join(files_touched[:16])
        more = f" (+{len(files_touched) - 16} more)" if len(files_touched) > 16 else ""
        lines.append(f"- Files YOU already edited/created earlier (on-disk changes are your own prior work): {shown}{more}")
    if cmds_run:
        lines.append("- Recent Commands Executed: " + " | ".join(cmds_run[-3:]))
    if tnames:
        lines.append("- Tools Used Earlier: " + ", ".join(tnames[:12]))
    if last_note:
        lines.append(f"- Last Milestone: {last_note}")
    lines.append("[Continue directly from the recent turns below without re-reading unchanged files.]")
    return "\n".join(lines)


def align_tail_boundary(msgs: list[Any], head_end: int, idx: int) -> int:
    """Align tail_start so it never starts on a dangling tool message or splits assistant(tool_calls) from tool results."""
    pos = max(head_end, min(idx, len(msgs) - 1))
    while pos > head_end and isinstance(msgs[pos], dict) and msgs[pos].get("role") == "tool":
        pos -= 1
    if (
        pos > head_end
        and isinstance(msgs[pos - 1], dict)
        and msgs[pos - 1].get("role") == "assistant"
        and msgs[pos - 1].get("tool_calls")
        and isinstance(msgs[pos], dict)
        and msgs[pos].get("role") == "tool"
    ):
        pos -= 1
    return pos
