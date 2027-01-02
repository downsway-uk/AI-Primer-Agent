"""Unified LLM Runtime, Hardware/Model Discovery, Gemini Relay, Stream Guards & Auto-Router Proxy."""

from __future__ import annotations


# ===========================================================================
# Stream & Loop Guards (absorbed from hub_router_guards.py)
# ===========================================================================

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
        self.max_think_chars = int(max_think_chars if max_think_chars is not None else (28000 if is_cloud else 64000))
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
        self.user_snoozed = False

    def start_clock(self, now: float | None = None) -> None:
        """Reset reasoning checkpoint clock when first real model token arrives (excludes cold load & prefill)."""
        t_now = time.monotonic() if now is None else float(now)
        self._start_t = t_now
        self._next_check_t = t_now + self.max_think_sec

    def snooze(self, now: float | None = None) -> None:
        """Resume streaming after user declines intervention; suppress further loop popups for the rest of this turn."""
        t_now = time.monotonic() if now is None else float(now)
        self.tripped = False
        self.reason = ""
        self.excerpt = ""
        self._think_buf = ""
        self._content_buf = ""
        self.user_snoozed = True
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
        if self.user_snoozed:
            return False, ""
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
            if (not self._saw_answer_or_tool) and self.max_think_chars > 0 and self._think_chars >= self.max_think_chars:
                self.tripped = True
                self.reason = f"excessive thinking ({self._think_chars:,} chars without tool call or answer)"
                self.excerpt = self._think_buf[-180:].strip()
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
_READ_TOOL_NAMES = frozenset({"read_files", "read_file", "desktop-commander__read_file", "read_multiple_files"})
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


_USER_INPUT_TAG_RE = re.compile(r"</?user_input(?:\s+[^>]*)?>", re.IGNORECASE)
_LOCAL_FAST_CHAT_RE = re.compile(
    r"^(?:hi+|hello+|hey+|yo|sup|hiya|howdy|morning|good\s+(?:morning|afternoon|evening)|"
    r"thanks?(?:\s+you)?|thx|ty|cheers|ok(?:ay)?|cool|great|nice|awesome|perfect|got\s+it|understood|"
    r"test(?:ing)?|ping|(?:hi|hello|hey)\s+there|how\s+are\s+you(?:\s+doing)?|"
    r"are\s+you\s+(?:there|ready|online|working)|what\s+can\s+you\s+do|who\s+are\s+you|"
    r"what\s+model\s+are\s+you|ready)[\s!?.]*$",
    re.IGNORECASE,
)


def _trim_schema_desc(text: str, max_len: int) -> str:
    s = _WS_RE.sub(" ", str(text or "")).strip()
    if len(s) <= max_len:
        return s
    dot = s.find(". ", 24, max_len)
    if dot > 0:
        return s[: dot + 1]
    return s[: max_len - 1].rstrip() + "…"


def compact_local_tool_schemas(body: dict[str, Any], *, is_cloud: bool = False) -> tuple[dict[str, Any], int]:
    """Trim verbose multi-paragraph tool descriptions on Local/LAN slots while preserving 100% of names/params/enums/required."""
    if is_cloud:
        return body, 0
    tools = body.get("tools")
    if not isinstance(tools, list) or not tools:
        return body, 0
    saved_chars = 0
    out_tools: list[Any] = []
    for item in tools:
        if not isinstance(item, dict) or not isinstance(item.get("function"), dict):
            out_tools.append(item)
            continue
        fn = dict(item["function"])
        desc = fn.get("description")
        if isinstance(desc, str) and len(desc) > 180:
            short = _trim_schema_desc(desc, 180)
            saved_chars += max(0, len(desc) - len(short))
            fn["description"] = short
        params = fn.get("parameters")
        if isinstance(params, dict) and isinstance(params.get("properties"), dict):
            new_props: dict[str, Any] = {}
            changed_p = False
            for pk, pv in params["properties"].items():
                if isinstance(pv, dict) and isinstance(pv.get("description"), str) and len(pv["description"]) > 96:
                    sp = _trim_schema_desc(pv["description"], 96)
                    saved_chars += max(0, len(pv["description"]) - len(sp))
                    new_props[pk] = dict(pv, description=sp)
                    changed_p = True
                else:
                    new_props[pk] = pv
            if changed_p:
                fn["parameters"] = dict(params, properties=new_props)
        out_tools.append(dict(item, function=fn))
    if saved_chars <= 0:
        return body, 0
    return dict(body, tools=out_tools), saved_chars


def compact_local_conversational_payload(body: dict[str, Any], *, is_local: bool = True) -> tuple[dict[str, Any], bool]:
    """Fast-path pure greetings/check-ins on Local slots (~180 tok vs ~7,000 tok) so responses arrive in ~1-3s."""
    if not is_local:
        return body, False
    msgs = body.get("messages")
    if not isinstance(msgs, list) or not msgs:
        return body, False
    if any(
        isinstance(m, dict) and (m.get("role") == "tool" or bool(m.get("tool_calls")))
        for m in msgs[-3:]
    ):
        return body, False
    last_user_idx = -1
    for i in range(len(msgs) - 1, -1, -1):
        if isinstance(msgs[i], dict) and msgs[i].get("role") == "user":
            last_user_idx = i
            break
    if last_user_idx < 0:
        return body, False
    raw_u = _content_to_text(msgs[last_user_idx].get("content"))
    clean_u = _WS_RE.sub(" ", _USER_INPUT_TAG_RE.sub(" ", raw_u)).strip()
    if not clean_u or len(clean_u) > 120 or not _LOCAL_FAST_CHAT_RE.match(clean_u):
        return body, False
    sys_len = sum(len(_content_to_text(m.get("content"))) for m in msgs if isinstance(m, dict) and m.get("role") in ("system", "developer"))
    tools_n = len(body.get("tools") or body.get("functions") or [])
    if sys_len < 1200 and tools_n < 4:
        return body, False
    mode_now = detect_latest_session_mode(msgs) or "plan"
    sys_short = (
        f"You are Cline, an AI coding and IT assistant in AI Primer Agent (currently in {mode_now.upper()} mode). "
        "Reply briefly, clearly, and helpfully to the user's greeting or check-in, and ask what task they would like to work on."
    )
    tail: list[dict[str, Any]] = []
    for m in msgs:
        if not isinstance(m, dict):
            continue
        r = str(m.get("role") or "")
        if r not in ("user", "assistant") or m.get("tool_calls"):
            continue
        t = _WS_RE.sub(" ", _USER_INPUT_TAG_RE.sub(" ", _content_to_text(m.get("content")))).strip()
        if t:
            tail.append({"role": r, "content": t[:400]})
    kept = tail[-4:] if tail else [{"role": "user", "content": clean_u}]
    fast_body = {
        k: v for k, v in body.items()
        if k not in ("messages", "tools", "functions", "tool_choice")
    }
    fast_body["messages"] = [{"role": "system", "content": sys_short}] + kept
    fast_body["chat_template_kwargs"] = {"enable_thinking": False}
    return fast_body, True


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




def deduplicate_superseded_tool_reads(msgs: list[Any], *, protected_tail_tools: int = 4) -> int:
    """Stub older duplicate file-read tool results when a newer read of the exact same target exists."""
    call_targets: dict[str, str] = {}
    for m in msgs:
        if not isinstance(m, dict) or m.get("role") != "assistant":
            continue
        for tc in (m.get("tool_calls") or []):
            if not isinstance(tc, dict):
                continue
            tc_id = str(tc.get("id") or "").strip()
            fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
            fname = str(fn.get("name") or "").strip().lower()
            if not tc_id or fname not in _READ_TOOL_NAMES:
                continue
            raw_a = fn.get("arguments")
            try:
                args = raw_a if isinstance(raw_a, dict) else json.loads(str(raw_a or "{}"))
            except Exception:
                continue
            if not isinstance(args, dict):
                continue
            if isinstance(args.get("files"), list) and args["files"]:
                parts = sorted(
                    f"{str(f.get('path') or '').lower()}:{f.get('start_line') or ''}-{f.get('end_line') or ''}"
                    for f in args["files"] if isinstance(f, dict) and f.get("path")
                )
                if parts:
                    call_targets[tc_id] = "|".join(parts)
            else:
                fp = str(args.get("path") or args.get("file_path") or "").strip()
                if fp:
                    call_targets[tc_id] = f"{fp.lower()}:{args.get('offset') or args.get('start_line') or ''}-{args.get('length') or args.get('end_line') or ''}"

    tool_idxs = [i for i, m in enumerate(msgs) if isinstance(m, dict) and m.get("role") == "tool"]
    protected = set(tool_idxs[-max(1, int(protected_tail_tools)):])
    latest_by_sig: dict[str, int] = {}
    for idx in tool_idxs:
        sig = call_targets.get(str(msgs[idx].get("tool_call_id") or "").strip())
        if sig:
            latest_by_sig[sig] = idx

    deduped = 0
    for idx in tool_idxs:
        if idx in protected:
            continue
        sig = call_targets.get(str(msgs[idx].get("tool_call_id") or "").strip())
        if not sig or latest_by_sig.get(sig, -1) <= idx:
            continue
        txt = _content_to_text(msgs[idx].get("content"))
        if len(txt) <= 320:
            continue
        short_lbl = Path(sig.split("|", 1)[0].split(":", 2)[0]).name or "file"
        stub = f"[Archived earlier read of {short_lbl} — superseded by a newer read later in this session]"
        msgs[idx]["content"] = [{"type": "text", "text": stub}] if isinstance(msgs[idx].get("content"), list) else stub
        deduped += 1
    return deduped


def archive_compacted_messages(
    middle: list[Any],
    archive_dir: Path | str | None,
    *,
    trigger_reason: str = "",
    redact_fn=None,
) -> str:
    """Persist secret-redacted folded/stripped messages to <archive_dir>/context_archive_*.md for lossless lookup."""
    if not middle or not archive_dir:
        return ""
    try:
        adir = Path(archive_dir)
        adir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        digest_id = f"{abs(hash((len(middle), str(middle[0])[:120]))) % 10000:04d}"
        out_p = adir / f"context_archive_{stamp}_{digest_id}.md"
        lines = [
            f"# Archived Earlier Session Context ({time.strftime('%Y-%m-%d %H:%M:%S')})",
            "",
            f"- **Trigger:** `{trigger_reason or 'auto-compact'}`",
            f"- **Archived Messages:** {len(middle)}",
            "",
        ]
        for idx, m in enumerate(middle, 1):
            if not isinstance(m, dict):
                continue
            role = str(m.get("role") or "unknown").upper()
            txt = _content_to_text(m.get("content")).strip()
            if len(txt) > 12000:
                txt = txt[:8000] + f"\n... [truncated {len(txt) - 10000:,} chars] ...\n" + txt[-2000:]
            tcs = m.get("tool_calls") if isinstance(m.get("tool_calls"), list) else []
            tc_names = [str((tc.get("function") or {}).get("name") or "") for tc in tcs if isinstance(tc, dict)]
            hdr = f"## {idx}. {role}" + (f" (tools: {', '.join(n for n in tc_names if n)})" if tc_names else "")
            lines.append(hdr)
            if txt:
                lines.append(txt)
            lines.append("")
        raw_md = "\n".join(lines)
        if callable(redact_fn):
            raw_md = redact_fn(raw_md)
        out_p.write_text(raw_md, encoding="utf-8", newline="\n")
        return str(out_p)
    except Exception:
        return ""


def extract_folded_digest(
    middle: list[Any],
    head_msgs: list[Any],
    *,
    strip_thinking_fn=None,
    redact_fn=None,
    archive_path: str = "",
) -> str:
    """Build a compact, deterministic state digest for folded history (zero volatile counters -> KV-cache stable)."""
    latest_mode = detect_latest_session_mode(middle)
    head_text = "\n".join(_content_to_text(m.get("content")) for m in head_msgs if isinstance(m, dict))
    files_touched: list[str] = []
    seen_files: set[str] = set()
    cmds_run: list[str] = []
    tnames: list[str] = []
    last_note = ""
    last_plan = ""

    for mm in middle:
        if not isinstance(mm, dict) or mm.get("role") != "assistant":
            continue
        txt = _content_to_text(mm.get("content"))
        if callable(strip_thinking_fn):
            txt = strip_thinking_fn(txt)
        txt = _WS_RE.sub(" ", txt).strip()
        if txt:
            last_note = txt[:260]
            if any(k in txt.lower() for k in ("implementation plan", "verification plan", "phase 1", "step 1", "proposed plan")):
                last_plan = txt[:420]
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
    if last_plan:
        lines.append(f"- Prior Plan Summary: {last_plan}")
    if last_note:
        lines.append(f"- Last Milestone: {last_note}")
    if archive_path:
        lines.append(f"- Archived Earlier Context: {archive_path} (only read_files if you need an exact older detail)")
    lines.append("[Continue directly from the recent turns below without re-reading unchanged files.]")
    return "\n".join(lines)


def _anthropic_msg_text(msg: dict[str, Any]) -> str:
    c = msg.get("content")
    if isinstance(c, str):
        return c
    parts: list[str] = []
    for blk in (c or []):
        if not isinstance(blk, dict):
            continue
        bt = blk.get("type")
        if bt == "text":
            parts.append(str(blk.get("text") or ""))
        elif bt == "tool_result":
            rc = blk.get("content")
            if isinstance(rc, str):
                parts.append(rc)
            elif isinstance(rc, list):
                parts.append("\n".join(str(x.get("text") or "") for x in rc if isinstance(x, dict)))
    return "\n".join(p for p in parts if p)


def _has_block_type(msg: dict[str, Any], btype: str) -> bool:
    c = msg.get("content")
    return isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == btype for b in c)


def _write_prelaunch_archive(
    middle: list[dict[str, Any]],
    raw_text: str,
    sid: str,
    eff_ctx: int,
    archive_dir: str | Path | None,
    *,
    redact_fn=None,
) -> tuple[str, str]:
    if not archive_dir:
        return "", ""
    try:
        adir = Path(archive_dir)
        adir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        red = redact_fn if callable(redact_fn) else (lambda s: s)
        bkp = adir / f"session_backup_{sid}_{stamp}.json"
        bkp.write_text(red(raw_text), encoding="utf-8", newline="\n")
        md_lines = [
            f"# Pre-Launch Archived Cline Session ({time.strftime('%Y-%m-%d %H:%M:%S')})",
            "", f"- **Session ID:** `{sid}`",
            f"- **Archived Messages:** {len(middle)} (pre-launch trim for {eff_ctx:,}-tok window)", "",
        ]
        for idx_m, m in enumerate(middle, 1):
            role_u = str(m.get("role") or "unknown").upper()
            t_names = [str(b.get("name") or "") for b in (m.get("content") or []) if isinstance(b, dict) and b.get("type") == "tool_use"]
            body_t = _anthropic_msg_text(m).strip()
            if len(body_t) > 10000:
                body_t = body_t[:7000] + f"\n... [truncated {len(body_t) - 9000:,} chars] ...\n" + body_t[-2000:]
            md_lines.append(f"## {idx_m}. {role_u}" + (f" (tools: {', '.join(n for n in t_names if n)})" if t_names else ""))
            if body_t:
                md_lines.append(body_t)
            md_lines.append("")
        arch_p = adir / f"session_archive_{sid}_{stamp}.md"
        arch_p.write_text(red("\n".join(md_lines)), encoding="utf-8", newline="\n")
        return str(arch_p), str(bkp)
    except Exception:
        return "", ""


def _build_prelaunch_digest(middle: list[dict[str, Any]], arch_md_path: str) -> str:
    latest_mode, last_plan, last_note = "", "", ""
    files_edited: list[str] = []
    seen_f: set[str] = set()
    for m in middle:
        txt = _anthropic_msg_text(m)
        if txt:
            md_det = detect_latest_session_mode([{"role": m.get("role"), "content": txt}])
            if md_det:
                latest_mode = md_det
        if m.get("role") == "assistant":
            clean_t = _WS_RE.sub(" ", txt).strip()
            if clean_t:
                last_note = clean_t[:260]
                if any(k in clean_t.lower() for k in ("implementation plan", "verification plan", "phase 1", "step 1", "proposed plan")):
                    last_plan = clean_t[:420]
            for b in (m.get("content") or []):
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    nm = str(b.get("name") or "").strip().lower()
                    inp = b.get("input") if isinstance(b.get("input"), dict) else {}
                    if nm in _WRITE_TOOL_NAMES:
                        fp = str(inp.get("path") or inp.get("file_path") or "").strip()
                        if fp:
                            sf = Path(fp).name if len(fp) > 64 else fp
                            if sf.lower() not in seen_f:
                                seen_f.add(sf.lower())
                                files_edited.append(sf)
    d_lines = ["[Archived Earlier Session State — Pre-Launch Context Trim]"]
    if latest_mode == "act":
        d_lines.append("- Active Mode: ACT MODE (implementation allowed).")
    elif latest_mode == "plan":
        d_lines.append("- Active Mode: PLAN MODE (explore/plan only until Act mode).")
    if files_edited:
        d_lines.append("- Files already edited/created earlier: " + ", ".join(files_edited[:16]))
    if last_plan:
        d_lines.append(f"- Prior Plan Summary: {last_plan}")
    if last_note:
        d_lines.append(f"- Last Milestone: {last_note}")
    if arch_md_path:
        d_lines.append(f"- Full Archived History: {arch_md_path} (only read_files if you need an exact older detail)")
    d_lines.append("[Continue seamlessly from the recent turns below.]")
    return "\n".join(d_lines)


def archive_and_trim_cline_session_file(
    messages_path: str | Path,
    max_ctx_tokens: int,
    *,
    archive_dir: str | Path | None = None,
    target_ratio: float = 0.60,
    low_ratio: float = 0.38,
    min_tail_msgs: int = 6,
    redact_fn=None,
) -> dict[str, Any]:
    """Pre-launch remedial archiving: back up & archive oversized .messages.json and trim atomically."""
    import os as _os

    p = Path(messages_path) if messages_path else None
    if not p or not p.is_file():
        return {"trimmed": False, "reason": "missing"}
    try:
        fsize = p.stat().st_size
    except OSError:
        return {"trimmed": False, "reason": "stat_error"}
    eff_ctx = max(8192, int(max_ctx_tokens or 32768))
    target_tok = max(8000, int(eff_ctx * float(target_ratio)))
    est_before = int(fsize / 3.3) + 4000
    if est_before <= target_tok:
        return {"trimmed": False, "before_tokens": est_before, "after_tokens": est_before, "reason": "fits"}

    try:
        raw_text = p.read_text(encoding="utf-8")
        doc = json.loads(raw_text)
    except Exception:
        return {"trimmed": False, "reason": "invalid_json"}
    if not isinstance(doc, dict) or not isinstance(doc.get("messages"), list):
        return {"trimmed": False, "reason": "unrecognized_schema"}
    msgs: list[Any] = doc["messages"]
    if len(msgs) <= max(8, int(min_tail_msgs) + 2):
        return {"trimmed": False, "before_tokens": est_before, "after_tokens": est_before, "reason": "too_few_msgs"}
    if not all(isinstance(m, dict) and m.get("role") in ("user", "assistant") and isinstance(m.get("content"), list) for m in msgs):
        return {"trimmed": False, "reason": "unrecognized_schema"}

    head_end = 1 if msgs[0].get("role") == "user" and not _has_block_type(msgs[0], "tool_result") else 0
    low_budget_chars = max(6000, int((max(4000, int(eff_ctx * float(low_ratio))) - 4000) * 3.3))
    plain_user_idxs = [
        i for i in range(head_end + 1, len(msgs))
        if msgs[i].get("role") == "user" and not _has_block_type(msgs[i], "tool_result")
    ]
    if not plain_user_idxs:
        return {"trimmed": False, "before_tokens": est_before, "after_tokens": est_before, "reason": "no_clean_boundary"}

    tail_start = plain_user_idxs[-1]
    for cand in reversed(plain_user_idxs):
        tail_chars = len(json.dumps(msgs[cand:], ensure_ascii=False))
        if tail_chars <= low_budget_chars:
            tail_start = cand
        elif (len(msgs) - tail_start) >= int(min_tail_msgs):
            break
    if tail_start <= head_end + 1:
        return {"trimmed": False, "before_tokens": est_before, "after_tokens": est_before, "reason": "nothing_to_fold"}

    middle = msgs[head_end:tail_start]
    sid = str(doc.get("sessionId") or p.stem.replace(".messages", "")).strip() or "session"
    stamp = time.strftime("%Y%m%d_%H%M%S")
    arch_md_path, backup_json_path = _write_prelaunch_archive(
        middle, raw_text, sid, eff_ctx, archive_dir, redact_fn=redact_fn,
    )
    digest_msg = {
        "id": f"hub_prelaunch_archive_{stamp}",
        "role": "assistant",
        "content": [{"type": "text", "text": _build_prelaunch_digest(middle, arch_md_path)}],
        "ts": int(time.time() * 1000),
    }
    if head_end:
        new_msgs = msgs[:head_end] + [digest_msg] + msgs[tail_start:]
    else:
        goal_msg = {"id": f"hub_prelaunch_goal_{stamp}", "role": "user", "content": [{"type": "text", "text": "Resume project task from archived session state."}], "ts": int(time.time() * 1000)}
        new_msgs = [goal_msg, digest_msg] + msgs[tail_start:]

    new_doc = dict(doc, messages=new_msgs, updated_at=int(time.time() * 1000))
    new_raw = json.dumps(new_doc, ensure_ascii=False)
    est_after = int(len(new_raw.encode("utf-8")) / 3.3) + 4000
    if est_after >= est_before:
        return {"trimmed": False, "before_tokens": est_before, "after_tokens": est_before, "reason": "no_reduction"}

    tmp_p = p.with_suffix(".json.tmp")
    try:
        tmp_p.write_text(new_raw, encoding="utf-8", newline="\n")
        _os.replace(str(tmp_p), str(p))
    except Exception as ex:
        try:
            tmp_p.unlink(missing_ok=True)
        except OSError:
            pass
        return {"trimmed": False, "reason": f"write_error: {ex}"}

    return {
        "trimmed": True, "session_id": sid, "before_tokens": est_before, "after_tokens": est_after,
        "archived_messages": len(middle), "kept_messages": len(new_msgs),
        "archive_path": arch_md_path, "backup_path": backup_json_path,
    }


def save_kv_prefix_snapshot(
    cache_dir: str | Path | None,
    mode: str,
    system_msg: dict[str, Any] | None,
    tools: list[Any] | None,
    *,
    redact_fn=None,
) -> Path | None:
    """Persist the exact (system_msg, tools) prefix per mode so LocalLLM pre-warming hits 100% KV cache."""
    if not cache_dir or not isinstance(system_msg, dict):
        return None
    m_key = "act" if str(mode or "").strip().lower() == "act" else "plan"
    try:
        cdir = Path(cache_dir)
        cdir.mkdir(parents=True, exist_ok=True)
        p = cdir / ".kv_prefix_cache.json"
        doc: dict[str, Any] = {}
        if p.is_file():
            try:
                old = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(old, dict):
                    doc = old
            except Exception:
                doc = {}
        sys_txt = _content_to_text(system_msg.get("content"))
        if callable(redact_fn):
            sys_txt = redact_fn(sys_txt)
        doc[m_key] = {
            "system": {"role": "system", "content": sys_txt},
            "tools": list(tools or []),
            "updated_at": int(time.time()),
        }
        p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8", newline="\n")
        return p
    except Exception:
        return None


def load_kv_prefix_snapshot(cache_dir: str | Path | None, mode: str = "plan") -> dict[str, Any] | None:
    """Load the cached (system, tools) prefix for mode ('plan' or 'act'), falling back to any saved mode."""
    if not cache_dir:
        return None
    p = Path(cache_dir) / ".kv_prefix_cache.json"
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            return None
        m_key = "act" if str(mode or "").strip().lower() == "act" else "plan"
        hit = doc.get(m_key) or doc.get("plan") or doc.get("act")
        return hit if isinstance(hit, dict) and isinstance(hit.get("system"), dict) else None
    except Exception:
        return None


def build_prewarm_openai_messages(
    messages_json_path: str | Path | None,
    system_msg: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Convert Cline's Anthropic-block .messages.json + system message into an OpenAI messages[] prefix."""
    out: list[dict[str, Any]] = []
    if isinstance(system_msg, dict) and _content_to_text(system_msg.get("content")).strip():
        out.append({"role": "system", "content": _content_to_text(system_msg.get("content"))})
    p = Path(messages_json_path) if messages_json_path else None
    if not p or not p.is_file():
        return out
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return out
    if not out and isinstance(doc, dict) and isinstance(doc.get("system_prompt"), str) and doc["system_prompt"].strip():
        out.append({"role": "system", "content": doc["system_prompt"]})
    for m in (doc.get("messages") or []) if isinstance(doc, dict) else []:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "")
        blocks = m.get("content") if isinstance(m.get("content"), list) else []
        if role == "assistant":
            texts = [str(b.get("text") or "") for b in blocks if isinstance(b, dict) and b.get("type") == "text" and b.get("text")]
            tcs = []
            for b in blocks:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    inp = b.get("input")
                    args_s = json.dumps(inp, ensure_ascii=False) if not isinstance(inp, str) else inp
                    tcs.append({"id": str(b.get("id") or ""), "type": "function", "function": {"name": str(b.get("name") or ""), "arguments": args_s}})
            am: dict[str, Any] = {"role": "assistant", "content": "\n".join(texts)}
            if tcs:
                am["tool_calls"] = tcs
            out.append(am)
        elif role == "user":
            t_res = [b for b in blocks if isinstance(b, dict) and b.get("type") == "tool_result"]
            for tr in t_res:
                rc = tr.get("content")
                rt = rc if isinstance(rc, str) else "\n".join(str(x.get("text") or "") for x in (rc or []) if isinstance(x, dict))
                out.append({"role": "tool", "tool_call_id": str(tr.get("tool_use_id") or ""), "content": rt})
            texts = [str(b.get("text") or "") for b in blocks if isinstance(b, dict) and b.get("type") == "text" and b.get("text")]
            if texts:
                out.append({"role": "user", "content": "\n".join(texts)})
    return out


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


# ===========================================================================
# Local Gemini OpenAI-Compatible Relay (absorbed from gemini_relay.py)
# ===========================================================================

import atexit
import ctypes
import http.client
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

UPSTREAM_HOST = "generativelanguage.googleapis.com"
UPSTREAM_PORT = 443
_LOOPBACK_PREFIX = "http://127.0.0.1:"
_HOP_BY_HOP = frozenset({
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "host", "accept-encoding",
})


def _read_request_body(handler: BaseHTTPRequestHandler) -> bytes:
    te = (handler.headers.get("Transfer-Encoding") or "").lower()
    if "chunked" in te:
        chunks: list[bytes] = []
        while True:
            size_line = handler.rfile.readline()
            if not size_line:
                break
            size_str = size_line.split(b";", 1)[0].strip()
            if not size_str:
                continue
            size = int(size_str, 16)
            if size == 0:
                while True:
                    trailer = handler.rfile.readline()
                    if not trailer or trailer in (b"\r\n", b"\n"):
                        break
                break
            chunks.append(handler.rfile.read(size))
            handler.rfile.readline()
        return b"".join(chunks)
    cl = handler.headers.get("Content-Length")
    if cl:
        return handler.rfile.read(int(cl))
    return b""


class _GeminiRelayHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _forward(self) -> None:
        body = _read_request_body(self)
        path = self.path if self.path.startswith("/") else "/" + self.path
        if not (path.startswith("/v1beta/") or path.startswith("/v1/") or path in ("/v1beta", "/v1")):
            path = "/v1beta" + path

        fwd_headers = {k: v for k, v in self.headers.items() if k.lower() not in _HOP_BY_HOP}
        fwd_headers["Host"] = UPSTREAM_HOST
        fwd_headers["Accept-Encoding"] = "identity"
        if body:
            fwd_headers["Content-Length"] = str(len(body))

        conn: http.client.HTTPSConnection | None = None
        try:
            resp = None
            last_ex: Exception | None = None
            for attempt in range(3):
                try:
                    ctx = ssl.create_default_context()
                    if attempt == 1:
                        ctx.maximum_version = ssl.TLSVersion.TLSv1_2
                    conn = http.client.HTTPSConnection(UPSTREAM_HOST, UPSTREAM_PORT, timeout=120, context=ctx)
                    conn.request(self.command, path, body=body if body else None, headers=fwd_headers)
                    resp = conn.getresponse()
                    break
                except (ConnectionResetError, http.client.RemoteDisconnected, BrokenPipeError, ssl.SSLError, OSError) as ex:
                    last_ex = ex
                    if conn:
                        try:
                            conn.close()
                        except Exception:
                            pass
                        conn = None
                    if attempt < 2:
                        time.sleep(0.25 * (attempt + 1))
                        continue
                    raise
            assert resp is not None

            self.send_response(resp.status, resp.reason)
            ct = resp.getheader("Content-Type") or "application/json"
            is_stream = ("event-stream" in ct.lower()) or ("alt=sse" in path.lower())
            for k, v in resp.getheaders():
                kl = k.lower()
                if kl in _HOP_BY_HOP or (is_stream and kl == "content-length"):
                    continue
                self.send_header(k, v)
            if is_stream:
                self.send_header("Transfer-Encoding", "chunked")
                self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()

            if is_stream:
                while True:
                    chunk = resp.read(4096)
                    if not chunk:
                        break
                    self.wfile.write(f"{len(chunk):x}\r\n".encode("ascii") + chunk + b"\r\n")
                    self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
            else:
                self.wfile.write(resp.read())
                self.wfile.flush()
            self.close_connection = True
        except Exception as ex:
            err = json.dumps({"error": {"code": 502, "message": f"Gemini local relay error: {ex}"}}).encode("utf-8")
            try:
                self.send_response(502)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(err)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(err)
                self.wfile.flush()
            except OSError:
                pass
            self.close_connection = True
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

    def do_GET(self) -> None:
        self._forward()

    def do_POST(self) -> None:
        self._forward()

    def do_PUT(self) -> None:
        self._forward()

    def do_PATCH(self) -> None:
        self._forward()


def _resolve_node_worker() -> tuple[str, str] | None:
    """Locate node.exe + gemini_relay_node.cjs outside sys._MEIPASS (works from source and frozen .exe)."""
    try:
        import storage as _hp
        node = _hp.find_portable_node()
        script = _hp.resolve_runtime_helper("gemini_relay_node.cjs")
        if not script.is_file():
            script = Path(__file__).resolve().with_name("gemini_relay_node.cjs")
    except Exception:
        node = shutil.which("node") or ""
        script = Path(__file__).resolve().with_name("gemini_relay_node.cjs")
    if node and script.is_file():
        return node, str(script)
    return None


def _resolve_console_python() -> str | None:
    """When running under pythonw.exe on Windows, locate sibling python.exe for outbound TLS."""
    if getattr(sys, "frozen", False):
        return None
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        cand = exe.with_name("python.exe")
        if cand.is_file():
            return str(cand)
    return None


class GeminiRelayServer:
    """Loopback relay bound strictly to 127.0.0.1 (prefers hidden node.exe worker matching VSCodium TLS)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._srv: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen | None = None
        self._url: str = ""
        self._port: int = 0

    @property
    def base_url(self) -> str:
        if self._url:
            return self._url
        return f"http://127.0.0.1:{self._port}/v1beta" if self._port else ""

    def is_running(self) -> bool:
        if self._proc is not None:
            return self._proc.poll() is None and bool(self._url)
        return self._srv is not None and self._port > 0

    def _spawn_worker(self, cmd: list[str]) -> str | None:
        no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            import storage as _hp
            env = _hp.clean_subprocess_env()
            work_dir = str(_hp.get_app_root())
            dll_ctx = _hp.isolated_child_dll_dir()
        except Exception:
            from contextlib import nullcontext
            env = os.environ.copy()
            work_dir = str(Path.home())
            dll_ctx = nullcontext()
        env.pop("NODE_TLS_REJECT_UNAUTHORIZED", None)
        with dll_ctx:
            proc = subprocess.Popen(
                cmd, cwd=work_dir, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", env=env,
                close_fds=True, creationflags=no_win,
            )
        assert proc.stdout is not None
        line = proc.stdout.readline().strip()
        if line.startswith("RELAY_URL="):
            self._proc = proc
            self._url = line.split("=", 1)[1].strip()
            return self._url
        try:
            proc.terminate()
        except Exception:
            pass
        return None

    def start(self) -> str:
        with self._lock:
            if self.is_running():
                return self.base_url
            node_info = _resolve_node_worker()
            if node_info:
                url = self._spawn_worker([node_info[0], node_info[1], "--parent-pid", str(os.getpid())])
                if url:
                    return url
            py_exe = _resolve_console_python()
            if py_exe:
                url = self._spawn_worker([py_exe, "-u", str(Path(__file__).resolve()), "--serve", "--parent-pid", str(os.getpid())])
                if url:
                    return url

            srv = ThreadingHTTPServer(("127.0.0.1", 0), _GeminiRelayHandler)
            srv.daemon_threads = True
            self._srv = srv
            self._port = int(srv.server_address[1])
            self._url = f"http://127.0.0.1:{self._port}/v1beta"
            self._thread = threading.Thread(target=srv.serve_forever, daemon=True)
            self._thread.start()
            return self._url

    def stop(self) -> None:
        with self._lock:
            if self._proc is not None:
                try:
                    self._proc.terminate()
                    self._proc.wait(timeout=2.0)
                except Exception:
                    try:
                        self._proc.kill()
                    except Exception:
                        pass
                self._proc = None
            if self._srv is not None:
                try:
                    self._srv.shutdown()
                    self._srv.server_close()
                except Exception:
                    pass
                self._srv = None
            self._port = 0
            self._url = ""


_RELAY = GeminiRelayServer()
_REGISTERED_ATEXIT = False
_ACTIVE_DATA_DIRS: set[Path] = set()


def _read_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _is_loopback_relay_url(url: str) -> bool:
    return isinstance(url, str) and url.startswith(_LOOPBACK_PREFIX)


def _port_open(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(url)
        with socket.create_connection((parsed.hostname or "127.0.0.1", parsed.port or 80), timeout=0.35):
            return True
    except OSError:
        return False


def _default_cline_data_dir() -> Path:
    try:
        import storage as _hp
        return _hp.get_portable_cline_data_dir()
    except Exception:
        return Path(__file__).resolve().parent.parent / "Cline" / "data"


def apply_gemini_base_url(base_url: str | None, data_dir: Path | None = None) -> None:
    """Set or clear the loopback Gemini baseUrl in isolated portable Cline\\data providers.json & globalState.json."""
    d = data_dir or _default_cline_data_dir()
    prov_path = d / "settings" / "providers.json"
    gs_path = d / "globalState.json"

    prov_doc = _read_json(prov_path)
    provs = prov_doc.get("providers")
    if isinstance(provs, dict) and isinstance(provs.get("gemini"), dict):
        st = provs["gemini"].get("settings")
        if isinstance(st, dict):
            changed = False
            if base_url:
                if st.get("baseUrl") != base_url:
                    st["baseUrl"] = base_url
                    changed = True
            else:
                if _is_loopback_relay_url(str(st.get("baseUrl") or "")):
                    st.pop("baseUrl", None)
                    changed = True
            if changed:
                _write_json(prov_path, prov_doc)

    gs_doc = _read_json(gs_path)
    if gs_doc:
        changed = False
        if base_url:
            if gs_doc.get("geminiBaseUrl") != base_url:
                gs_doc["geminiBaseUrl"] = base_url
                changed = True
        else:
            if _is_loopback_relay_url(str(gs_doc.get("geminiBaseUrl") or "")):
                gs_doc.pop("geminiBaseUrl", None)
                changed = True
        if changed:
            _write_json(gs_path, gs_doc)


def cleanup_stale_relay_urls(data_dir: Path | None = None) -> bool:
    """Remove any dead 127.0.0.1 Gemini baseUrl left behind by a crashed session."""
    d = data_dir or _default_cline_data_dir()
    prov_doc = _read_json(d / "settings" / "providers.json")
    gs_doc = _read_json(d / "globalState.json")
    cand = (
        (((prov_doc.get("providers") or {}).get("gemini") or {}).get("settings") or {}).get("baseUrl")
        or gs_doc.get("geminiBaseUrl")
        or ""
    )
    if _is_loopback_relay_url(str(cand)) and not _port_open(str(cand)):
        apply_gemini_base_url(None, data_dir=d)
        return True
    return False


def ensure_gemini_relay(data_dir: Path | None = None) -> str:
    """Start the loopback Gemini relay (or reuse an already-live relay) and point portable Cline to it."""
    global _REGISTERED_ATEXIT
    d = data_dir or _default_cline_data_dir()
    prov_doc = _read_json(d / "settings" / "providers.json")
    cur_url = str((((prov_doc.get("providers") or {}).get("gemini") or {}).get("settings") or {}).get("baseUrl") or "")
    if _is_loopback_relay_url(cur_url) and _port_open(cur_url):
        return cur_url
    url = _RELAY.start()
    apply_gemini_base_url(url, data_dir=d)
    _ACTIVE_DATA_DIRS.add(d)
    if not _REGISTERED_ATEXIT:
        atexit.register(stop_gemini_relay)
        _REGISTERED_ATEXIT = True
    return url


def stop_gemini_relay(data_dir: Path | None = None) -> None:
    """Stop the loopback relay and remove any temporary 127.0.0.1 baseUrl."""
    targets = {data_dir} if data_dir else set(_ACTIVE_DATA_DIRS) or {Path.home() / ".cline" / "data"}
    for d in targets:
        try:
            apply_gemini_base_url(None, data_dir=d)
        except Exception:
            pass
    if data_dir is None:
        _ACTIVE_DATA_DIRS.clear()
        _RELAY.stop()


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return True
    if os.name == "nt":
        SYNCHRONIZE = 0x00100000
        h = ctypes.windll.kernel32.OpenProcess(SYNCHRONIZE, False, int(pid))
        if not h:
            return False
        try:
            WAIT_TIMEOUT = 0x00000102
            return ctypes.windll.kernel32.WaitForSingleObject(h, 0) == WAIT_TIMEOUT
        finally:
            ctypes.windll.kernel32.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _run_standalone_worker(parent_pid: int) -> int:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _GeminiRelayHandler)
    srv.daemon_threads = True
    port = int(srv.server_address[1])
    print(f"RELAY_URL=http://127.0.0.1:{port}/v1beta", flush=True)

    def watch_parent() -> None:
        while _pid_alive(parent_pid):
            time.sleep(1.5)
        try:
            apply_gemini_base_url(None)
        except Exception:
            pass
        try:
            srv.shutdown()
        except Exception:
            pass

    if parent_pid > 0:
        threading.Thread(target=watch_parent, daemon=True).start()
    try:
        srv.serve_forever()
    finally:
        srv.server_close()
    return 0


# ===========================================================================
# Portable LocalLLM Manager & Hardware Detection (absorbed from hub_portable_llm.py)
# ===========================================================================

import concurrent.futures
import ctypes
import http.server
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import storage as _hp

_IDE_ROOT = _hp.get_app_root()
_SYSADMIN_BIN = _hp.get_sysadmin_bin_dir()
if str(_SYSADMIN_BIN) not in sys.path:
    sys.path.insert(0, str(_SYSADMIN_BIN))
import sysadmin_installer as si  # noqa: E402

IS_WINDOWS = platform.system() == "Windows"
_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_NEW_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
_UA = {"User-Agent": "Ai-Agent-Assistant/2.0"}

PORTABLE_LLM_DIRNAME = "LocalLLM"
DEFAULT_PORT = 11438
DEFAULT_CTX_SIZE = 32768
HEADROOM_FACTOR = 1.20


def _m(
    mid: str, name: str, alias: str, tier: str, params: str,
    size_gb: float, min_ram_gb: float, ctx: int, repo: str, fname: str, notes: str,
) -> dict:
    return {
        "id": mid, "name": name, "alias": alias, "tier": tier, "params": params,
        "size_gb": size_gb, "min_ram_gb": min_ram_gb, "ctx_default": ctx,
        "repo": repo, "filename": fname,
        "url": f"https://huggingface.co/{repo}/resolve/main/{fname}",
        "notes": notes,
    }


# Verified single-file Hugging Face GGUF models suitable for Cline tool-calling (--jinja)
MODEL_CATALOG: list[dict] = [
    _m("qwen2.5-coder-1.5b-q4", "Qwen2.5-Coder 1.5B Instruct (Q4_K_M)", "qwen2.5-coder-1.5b",
       "Ultra-Lite", "1.5B", 1.04, 4.0, 16384, "Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF",
       "qwen2.5-coder-1.5b-instruct-q4_k_m.gguf", "Fastest CPU/low-RAM option for quick Q&A and small edits."),
    _m("qwen2.5-coder-3b-q4", "Qwen2.5-Coder 3B Instruct (Q4_K_M)", "qwen2.5-coder-3b",
       "Lite", "3B", 1.96, 6.0, 24576, "Qwen/Qwen2.5-Coder-3B-Instruct-GGUF",
       "qwen2.5-coder-3b-instruct-q4_k_m.gguf", "Compact coding model for 4 GB VRAM or 8 GB RAM laptops."),
    _m("qwen3-4b-q4", "Qwen3 4B (Q4_K_M, Thinking + Tools)", "qwen3-4b",
       "Lite", "4B", 2.33, 6.0, 32768, "unsloth/Qwen3-4B-GGUF",
       "Qwen3-4B-Q4_K_M.gguf", "Strong small reasoning & tool-calling model for 4-6 GB VRAM."),
    _m("qwen2.5-coder-7b-q4", "Qwen2.5-Coder 7B Instruct (Q4_K_M)", "qwen2.5-coder-7b",
       "Recommended", "7B", 4.36, 8.0, 32768, "bartowski/Qwen2.5-Coder-7B-Instruct-GGUF",
       "Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf", "Balanced coding & SysAdmin default for 6-8 GB VRAM or 16 GB RAM."),
    _m("qwen3-8b-q4", "Qwen3 8B (Q4_K_M, Thinking + Tools)", "qwen3-8b",
       "Recommended", "8B", 4.68, 10.0, 32768, "unsloth/Qwen3-8B-GGUF",
       "Qwen3-8B-Q4_K_M.gguf", "Strong Cline agentic tool-calling & DuckDuckGo research for 8 GB VRAM."),
    _m("qwen2.5-coder-14b-q4", "Qwen2.5-Coder 14B Instruct (Q4_K_M)", "qwen2.5-coder-14b",
       "Pro Coding", "14B", 8.37, 16.0, 32768, "Qwen/Qwen2.5-Coder-14B-Instruct-GGUF",
       "qwen2.5-coder-14b-instruct-q4_k_m.gguf", "High-accuracy multi-file coding for 12-16 GB VRAM or 24 GB+ RAM."),
    _m("qwen3-14b-q4", "Qwen3 14B (Q4_K_M, Thinking + Tools)", "qwen3-14b",
       "Pro Coding", "14B", 8.38, 16.0, 32768, "unsloth/Qwen3-14B-GGUF",
       "Qwen3-14B-Q4_K_M.gguf", "Top mid-size reasoning & MCP web-search agent for 12-16 GB VRAM."),
    _m("qwen3-30b-a3b-q4", "Qwen3 30B-A3B MoE (Q4_K_M, Fast 3B Active)", "qwen3-30b-a3b",
       "Workstation", "30B MoE", 17.28, 24.0, 32768, "unsloth/Qwen3-30B-A3B-GGUF",
       "Qwen3-30B-A3B-Q4_K_M.gguf", "Fast Mixture-of-Experts model for 24 GB VRAM or 32 GB+ RAM workstations."),
    _m("qwen2.5-coder-32b-q4", "Qwen2.5-Coder 32B Instruct (Q4_K_M)", "qwen2.5-coder-32b",
       "Workstation", "32B", 18.49, 28.0, 32768, "bartowski/Qwen2.5-Coder-32B-Instruct-GGUF",
       "Qwen2.5-Coder-32B-Instruct-Q4_K_M.gguf", "Flagship local coding model for 24 GB VRAM or 32-64 GB RAM machines."),
]


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def local_llm_path_override_file(portable_root: Path) -> Path:
    return Path(portable_root) / "Data" / "local_llm_path.txt"


def _resolve_local_llm_in_root(root: Path) -> Path | None:
    """Check one root directory for Data\\local_llm_path.txt, LocalLLM\\ dir/junction, or LocalLLM*.lnk shortcut."""
    ptr = local_llm_path_override_file(root)
    if ptr.is_file():
        try:
            raw = ptr.read_text(encoding="utf-8", errors="ignore").strip().strip('"').strip("'")
            if raw:
                cand = Path(raw)
                if cand.is_dir():
                    return cand
        except OSError:
            pass
    direct = root / PORTABLE_LLM_DIRNAME
    if direct.is_dir():
        return direct
    if IS_WINDOWS and root.is_dir():
        try:
            lnk_cands = [root / f"{PORTABLE_LLM_DIRNAME}.lnk", root / f"{PORTABLE_LLM_DIRNAME} - Shortcut.lnk"]
            for p_extra in sorted(root.glob("*.lnk"), key=lambda x: x.name.lower()):
                if p_extra.name.lower().startswith("localllm") and p_extra not in lnk_cands:
                    lnk_cands.append(p_extra)
            for lp in lnk_cands:
                if lp.is_file():
                    tgt = _hp.resolve_windows_lnk_target(lp)
                    if tgt is not None and tgt.is_dir():
                        return tgt
        except OSError:
            pass
    return None


def portable_llm_dir(portable_root: Path) -> Path:
    root = Path(portable_root)
    hit = _resolve_local_llm_in_root(root)
    if hit is not None:
        return hit
    try:
        if _hp.is_shortcut_work_root(root):
            hit_inst = _resolve_local_llm_in_root(_hp.get_install_root().resolve())
            if hit_inst is not None:
                return hit_inst
    except Exception:
        pass
    return root / PORTABLE_LLM_DIRNAME


def llama_dir(portable_root: Path) -> Path:
    return portable_llm_dir(portable_root) / "llama"


def ddg_venv_dir(portable_root: Path) -> Path:
    return portable_llm_dir(portable_root) / "ddg_mcp"


def models_dir(portable_root: Path) -> Path:
    base = portable_llm_dir(portable_root)
    sub = base / "models"
    if sub.is_dir():
        return sub
    if base.is_dir() and any(base.glob("*.gguf")):
        return base
    return sub


def manifest_path(portable_root: Path) -> Path:
    return portable_llm_dir(portable_root) / "manifest.json"


def pid_file_path(portable_root: Path) -> Path:
    return portable_llm_dir(portable_root) / "server.pid"


def server_log_path(portable_root: Path) -> Path:
    return portable_llm_dir(portable_root) / "llama-server.log"


def models_preset_path(portable_root: Path) -> Path:
    return portable_llm_dir(portable_root) / "models_preset.ini"


def llama_server_exe(portable_root: Path) -> Path:
    name = "llama-server.exe" if IS_WINDOWS else "llama-server"
    base = llama_dir(portable_root)
    direct = base / name
    if direct.is_file():
        return direct
    root_llm = portable_llm_dir(portable_root)
    flat = root_llm / name
    if flat.is_file():
        return flat
    if base.is_dir():
        for p in base.rglob(name):
            if p.is_file():
                return p
    if root_llm.is_dir():
        for p in root_llm.glob(f"*/{name}"):
            if p.is_file():
                return p
    return direct


def clear_existing_local_llm_dir(portable_root: Path) -> None:
    """Remove any external LocalLLM folder pointer so <portable_root>\\LocalLLM is used."""
    ptr = local_llm_path_override_file(Path(portable_root))
    try:
        if ptr.is_file():
            ptr.unlink()
    except OSError:
        pass


def set_local_llm_dir_override(portable_root: Path, folder: str | Path) -> Path:
    """Persist a custom LocalLLM folder override (clears override if equal to <portable_root>\\LocalLLM)."""
    root = Path(portable_root).resolve()
    target = Path(folder).expanduser().resolve()
    default_dir = (root / PORTABLE_LLM_DIRNAME).resolve()
    ptr = local_llm_path_override_file(root)
    ptr.parent.mkdir(parents=True, exist_ok=True)
    if target == default_dir:
        clear_existing_local_llm_dir(root)
    else:
        ptr.write_text(str(target), encoding="utf-8")
    return target


def inspect_existing_local_llm_dir(folder: str | Path) -> dict:
    """Inspect a user-selected folder to locate an existing LocalLLM (llama-server + .gguf models)."""
    raw = Path(folder).expanduser().resolve() if str(folder or "").strip() else None
    if raw is None or not raw.is_dir():
        return {"ok": False, "detail": "Selected folder does not exist."}

    exe_name = "llama-server.exe" if IS_WINDOWS else "llama-server"

    def _find_exe_in(d: Path) -> Path | None:
        for cand in (d / "llama" / exe_name, d / exe_name):
            if cand.is_file():
                return cand
        for sub in (d / "llama", d):
            if sub.is_dir():
                for p in sub.glob(f"*/{exe_name}"):
                    if p.is_file():
                        return p
        return None

    candidates: list[Path] = [raw]
    if (raw / PORTABLE_LLM_DIRNAME).is_dir():
        candidates.insert(0, raw / PORTABLE_LLM_DIRNAME)
    if raw.name.lower() == "llama" and raw.parent.is_dir():
        candidates.append(raw.parent)

    resolved: Path | None = None
    exe_p: Path | None = None
    for cand in candidates:
        hit = _find_exe_in(cand)
        if hit is not None:
            resolved = cand
            exe_p = hit
            break
    if resolved is None or exe_p is None:
        return {
            "ok": False,
            "detail": f"Could not find {exe_name} inside '{raw}' (expected a LocalLLM folder containing llama\\{exe_name} or {exe_name}).",
        }

    scan_dirs: list[Path] = []
    if (resolved / "models").is_dir():
        scan_dirs.append(resolved / "models")
    scan_dirs.append(resolved)
    by_fname = {m["filename"].lower(): m for m in MODEL_CATALOG}
    seen_paths: set[str] = set()
    models: list[dict] = []
    for mdir in scan_dirs:
        it = mdir.rglob("*.gguf") if mdir.name.lower() == "models" else mdir.glob("*.gguf")
        for p in sorted(it, key=lambda x: str(x).lower()):
            rp = str(p.resolve()).lower()
            if rp in seen_paths or "mmproj" in p.name.lower():
                continue
            m_sh = _SHARD_RE.search(p.stem)
            if m_sh and int(m_sh.group(1)) > 1:
                continue
            seen_paths.add(rp)
            rel_name = str(p.relative_to(mdir)).replace("\\", "/")
            clean_stem = _strip_shard_suffix(p.stem)
            meta = by_fname.get(p.name.lower(), {})
            total_bytes = p.stat().st_size
            if m_sh:
                pref = clean_stem.lower() + "-"
                total_bytes = sum(
                    sib.stat().st_size for sib in p.parent.glob("*.gguf") if sib.name.lower().startswith(pref)
                )
            models.append({
                "filename": rel_name, "path": str(p),
                "size_gb": round(total_bytes / (1024 ** 3), 2),
                "alias": meta.get("alias") or clean_stem, "name": meta.get("name") or clean_stem,
            })

    man_doc: dict = {}
    mp = resolved / "manifest.json"
    if mp.is_file():
        try:
            doc = json.loads(mp.read_text(encoding="utf-8-sig"))
            if isinstance(doc, dict):
                man_doc = doc
        except Exception:
            pass
    port = int(man_doc.get("port") or DEFAULT_PORT)
    if port == 8088:
        port = DEFAULT_PORT
    act_model = str(man_doc.get("active_model") or "").strip()
    act_alias = str(man_doc.get("active_alias") or "").strip()
    if models and not act_alias:
        act_model, act_alias = models[0]["filename"], models[0]["alias"]
    elif models and act_model:
        hit_m = next((m for m in models if m["filename"].lower() == act_model.lower() or m["alias"].lower() == act_alias.lower()), None)
        if hit_m is None:
            act_model, act_alias = models[0]["filename"], models[0]["alias"]
    return {
        "ok": True, "resolved_dir": str(resolved), "exe_path": str(exe_p),
        "models": models, "active_model": act_model, "active_alias": act_alias, "port": port,
        "detail": f"Found {exe_p.name} and {len(models)} GGUF model(s) in {resolved}.",
    }

def configure_existing_local_llm_dir(
    portable_root: Path,
    existing_dir: str | Path,
    *,
    preferred_model: str = "",
) -> dict:
    """Point <portable_root> to an existing LocalLLM folder and return ready-to-save LLM 1 slot configuration."""
    info = inspect_existing_local_llm_dir(existing_dir)
    if not info.get("ok"):
        return info
    root = Path(portable_root).resolve()
    resolved = Path(info["resolved_dir"]).resolve()
    default_dir = (root / PORTABLE_LLM_DIRNAME).resolve()
    ptr = local_llm_path_override_file(root)
    ptr.parent.mkdir(parents=True, exist_ok=True)
    if resolved == default_dir:
        clear_existing_local_llm_dir(root)
    else:
        ptr.write_text(str(resolved), encoding="utf-8")

    models = list(info.get("models") or [])
    chosen = None
    pref = (preferred_model or "").strip().lower()
    if pref and models:
        chosen = next(
            (m for m in models if pref in (str(m["alias"]).lower(), str(m["filename"]).lower(), Path(str(m["filename"])).name.lower())),
            None,
        )
    if chosen is None and models:
        chosen = next(
            (m for m in models if m["alias"].lower() == str(info.get("active_alias") or "").lower()),
            models[0],
        )
    act_fname = str((chosen or {}).get("filename") or info.get("active_model") or "")
    act_alias = str((chosen or {}).get("alias") or info.get("active_alias") or (Path(act_fname).stem if act_fname else ""))
    port = int(info.get("port") or DEFAULT_PORT)
    if act_fname:
        try:
            save_manifest(root, {"active_model": act_fname, "active_alias": act_alias, "port": port})
        except Exception:
            pass
    base_url = f"http://127.0.0.1:{port}/v1"
    slot1_cfg = {
        "name": f"LocalLLM (llama-server :{port})",
        "tier": "Local",
        "provider": "openai",
        "base_url": base_url,
        "model": act_alias,
    } if act_alias else None
    return {
        "ok": True,
        "local_llm_dir": str(resolved),
        "exe_path": info["exe_path"],
        "port": port,
        "base_url": base_url,
        "active_model": act_fname,
        "active_alias": act_alias,
        "models": models,
        "slot1_cfg": slot1_cfg,
        "detail": f"Configured existing LocalLLM ({resolved})" + (f" — active model: {act_alias}" if act_alias else " — no .gguf models found yet"),
    }




def ddg_mcp_exe(portable_root: Path) -> Path:
    base = ddg_venv_dir(portable_root)
    return base / ("Scripts/duckduckgo-mcp-server.exe" if IS_WINDOWS else "bin/duckduckgo-mcp-server")


def ddg_venv_python(portable_root: Path) -> Path:
    base = ddg_venv_dir(portable_root)
    return base / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")



def load_manifest(portable_root: Path) -> dict:
    p = manifest_path(portable_root)
    default = {
        "schema_version": 1,
        "llama_tag": "",
        "backend": "vulkan",
        "port": DEFAULT_PORT,
        "ctx_size": DEFAULT_CTX_SIZE,
        "active_model": "",
        "active_alias": "",
        "gpu_device": "",
        "gpu_label": "",
        "ddg_installed": False,
        "updated_at": "",
    }
    if p.is_file():
        try:
            doc = json.loads(p.read_text(encoding="utf-8-sig"))
            if isinstance(doc, dict):
                default.update(doc)
        except Exception:
            pass
    # Migrate legacy port 8088 (intercepted by AV Web HTTP scanning) to AV-safe DEFAULT_PORT (11438)
    if int(default.get("port") or 0) == 8088:
        default["port"] = DEFAULT_PORT
    return default


def save_manifest(portable_root: Path, data: dict) -> Path:
    p = manifest_path(portable_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    merged = load_manifest(portable_root)
    merged.update(data)
    merged["updated_at"] = _utc_now()
    p.write_text(json.dumps(merged, indent=2), encoding="utf-8")
    return p


def _test_tcp(host: str, port: int, timeout: float = 0.8) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def _detect_ram_gb() -> tuple[float, float]:
    """Return (total_ram_gb, avail_ram_gb) using pure stdlib."""
    if IS_WINDOWS:
        try:
            class _MEMSTAT(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            ms = _MEMSTAT()
            ms.dwLength = ctypes.sizeof(_MEMSTAT)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
                return round(ms.ullTotalPhys / (1024 ** 3), 1), round(ms.ullAvailPhys / (1024 ** 3), 1)
        except Exception:
            pass
    else:
        try:
            meminfo = Path("/proc/meminfo")
            if meminfo.is_file():
                vals: dict[str, int] = {}
                for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                    parts = line.split()
                    if len(parts) >= 2 and parts[0].endswith(":"):
                        vals[parts[0][:-1]] = int(parts[1])
                tot = round(vals.get("MemTotal", 0) / (1024 ** 2), 1)
                av = round(vals.get("MemAvailable", vals.get("MemFree", 0)) / (1024 ** 2), 1)
                if tot > 0:
                    return tot, av
        except Exception:
            pass
    return 16.0, 8.0


def _gpu_vendor(name: str) -> str:
    low = (name or "").lower()
    if any(k in low for k in ("nvidia", "quadro", "geforce", "rtx", "gtx", "tesla")):
        return "NVIDIA"
    if any(k in low for k in ("amd", "radeon", "firepro", "rx ")):
        return "AMD"
    if any(k in low for k in ("intel", "arc", "iris", "uhd")):
        return "Intel"
    return "Other"


_LLAMA_DEV_RE = re.compile(
    r"^\s*([A-Za-z0-9_.-]+)\s*:\s*(.+?)\s*\((\d+)\s*MiB(?:,\s*(\d+)\s*MiB\s*free)?\)\s*$",
    re.I,
)


def parse_llama_list_devices(output: str) -> list[dict]:
    """Parse `llama-server --list-devices` output into structured GPU entries."""
    out: list[dict] = []
    seen: set[str] = set()
    for line in (output or "").splitlines():
        m = _LLAMA_DEV_RE.match(line)
        if not m:
            continue
        dev_id, name = m.group(1).strip(), m.group(2).strip()
        if not dev_id or dev_id.lower() in seen or "microsoft basic" in name.lower():
            continue
        seen.add(dev_id.lower())
        tot_mib = int(m.group(3))
        free_mib = int(m.group(4)) if m.group(4) else tot_mib
        out.append({
            "device_id": dev_id, "name": name, "vendor": _gpu_vendor(name),
            "vram_total_gb": round(tot_mib / 1024.0, 1),
            "vram_free_gb": round(free_mib / 1024.0, 1),
            "source": "llama-server",
        })
    return out


def _detect_gpus_from_llama_server(portable_root: Path | None) -> list[dict]:
    if not portable_root:
        return []
    exe = llama_server_exe(Path(portable_root))
    if not exe.is_file():
        return []
    try:
        with _hp.isolated_child_dll_dir():
            res = subprocess.run(
                [str(exe), "--list-devices"],
                stdin=subprocess.DEVNULL,
                capture_output=True, text=True, encoding="utf-8", errors="ignore",
                cwd=str(exe.parent), env=_hp.clean_subprocess_env(),
                timeout=15, creationflags=_NO_WIN,
            )
        return parse_llama_list_devices((res.stdout or "") + "\n" + (res.stderr or ""))
    except Exception:
        return []


def _detect_gpus_from_dxgi() -> list[dict]:
    """Zero-subprocess Windows DXGI hardware GPU probe (64-bit VRAM + real monitor output check, works in frozen runw.exe & RDP)."""
    if not IS_WINDOWS:
        return []
    out: list[dict] = []
    try:
        import ctypes.wintypes as wt

        class _GUID(ctypes.Structure):
            _fields_ = [("Data1", wt.DWORD), ("Data2", wt.WORD), ("Data3", wt.WORD), ("Data4", ctypes.c_ubyte * 8)]

        class _LUID(ctypes.Structure):
            _fields_ = [("LowPart", wt.DWORD), ("HighPart", wt.LONG)]

        class _DXGI_DESC1(ctypes.Structure):
            _fields_ = [
                ("Description", wt.WCHAR * 128),
                ("VendorId", wt.UINT), ("DeviceId", wt.UINT), ("SubSysId", wt.UINT), ("Revision", wt.UINT),
                ("DedicatedVideoMemory", ctypes.c_size_t),
                ("DedicatedSystemMemory", ctypes.c_size_t),
                ("SharedSystemMemory", ctypes.c_size_t),
                ("AdapterLuid", _LUID),
                ("Flags", wt.UINT),
            ]

        iid = _GUID(0x770AAE78, 0xF26F, 0x4DBA, (ctypes.c_ubyte * 8)(0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87))
        factory = ctypes.c_void_p()
        if ctypes.windll.dxgi.CreateDXGIFactory1(ctypes.byref(iid), ctypes.byref(factory)) != 0 or not factory.value:
            return []
        vtbl = ctypes.cast(ctypes.cast(factory, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        enum_ad1 = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wt.UINT, ctypes.POINTER(ctypes.c_void_p))(vtbl[12])
        rel_f = ctypes.WINFUNCTYPE(wt.ULONG, ctypes.c_void_p)(vtbl[2])
        by_luid: dict[tuple[int, int], dict] = {}
        try:
            i = 0
            while True:
                ad = ctypes.c_void_p()
                if enum_ad1(factory, i, ctypes.byref(ad)) != 0 or not ad.value:
                    break
                i += 1
                avtbl = ctypes.cast(ctypes.cast(ad, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
                enum_out = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wt.UINT, ctypes.POINTER(ctypes.c_void_p))(avtbl[7])
                get_d1 = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_DXGI_DESC1))(avtbl[10])
                rel_a = ctypes.WINFUNCTYPE(wt.ULONG, ctypes.c_void_p)(avtbl[2])
                try:
                    desc = _DXGI_DESC1()
                    if get_d1(ad, ctypes.byref(desc)) == 0:
                        if int(desc.Flags) & 2:  # DXGI_ADAPTER_FLAG_SOFTWARE
                            continue
                        name = str(desc.Description or "").strip()
                        low = name.lower()
                        if not name or any(s in low for s in ("microsoft basic", "microsoft remote", "virtual")):
                            continue
                        out_p = ctypes.c_void_p()
                        has_disp = (enum_out(ad, 0, ctypes.byref(out_p)) == 0 and bool(out_p.value))
                        if out_p.value:
                            ovtbl = ctypes.cast(ctypes.cast(out_p, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
                            ctypes.WINFUNCTYPE(wt.ULONG, ctypes.c_void_p)(ovtbl[2])(out_p)
                        vram_gb = round(int(desc.DedicatedVideoMemory) / (1024 ** 3), 1)
                        luid = (int(desc.AdapterLuid.LowPart), int(desc.AdapterLuid.HighPart))
                        prev = by_luid.get(luid)
                        if prev is not None:
                            prev["has_display"] = bool(prev.get("has_display") or has_disp)
                            if vram_gb > prev["vram_total_gb"]:
                                prev["vram_total_gb"] = vram_gb
                                prev["vram_free_gb"] = vram_gb
                        else:
                            entry = {
                                "name": name, "vendor": _gpu_vendor(name),
                                "vram_total_gb": vram_gb, "vram_free_gb": vram_gb,
                                "has_display": has_disp, "source": "dxgi",
                            }
                            by_luid[luid] = entry
                            out.append(entry)
                finally:
                    rel_a(ad)
        finally:
            rel_f(factory)
    except Exception:
        return []
    return out


def _read_winreg_gpu_vram_map() -> dict[str, int]:
    """Read accurate 64-bit HardwareInformation.qwMemorySize per DriverDesc via winreg (0 subprocesses)."""
    out: dict[str, int] = {}
    if not IS_WINDOWS:
        return out
    try:
        import winreg
        base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as k:
            idx = 0
            while True:
                try:
                    sub = winreg.EnumKey(k, idx)
                    idx += 1
                except OSError:
                    break
                if not sub.isdigit():
                    continue
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, f"{base}\\{sub}") as sk:
                        desc = str(winreg.QueryValueEx(sk, "DriverDesc")[0] or "").strip()
                        if not desc:
                            continue
                        best_b = 0
                        for vn in ("HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
                            try:
                                val = winreg.QueryValueEx(sk, vn)[0]
                                if isinstance(val, (bytes, bytearray)):
                                    val = int.from_bytes(val[:8], "little", signed=False)
                                val_i = int(val)
                                if val_i > best_b:
                                    best_b = val_i
                            except (OSError, ValueError, TypeError):
                                pass
                        if best_b > out.get(desc.lower(), 0):
                            out[desc.lower()] = best_b
                except OSError:
                    pass
    except Exception:
        pass
    return out


def _detect_gpus_from_os() -> list[dict]:
    """Detect all active physical GPUs (NVIDIA, AMD, Intel) with accurate 64-bit VRAM."""
    nv_by_norm: dict[str, dict] = {}
    nv_list: list[dict] = []
    nv = shutil.which("nvidia-smi")
    if nv:
        try:
            with _hp.isolated_child_dll_dir():
                res = subprocess.run(
                    [nv, "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
                    stdin=subprocess.DEVNULL,
                    capture_output=True, text=True, encoding="utf-8", errors="ignore",
                    env=_hp.clean_subprocess_env(), timeout=6, creationflags=_NO_WIN,
                )
            if res.returncode == 0 and res.stdout.strip():
                for line in res.stdout.strip().splitlines():
                    parts = [x.strip() for x in line.split(",")]
                    if len(parts) >= 3:
                        item = {
                            "name": parts[0], "vendor": "NVIDIA",
                            "vram_total_gb": round(float(parts[1]) / 1024.0, 1),
                            "vram_free_gb": round(float(parts[2]) / 1024.0, 1),
                            "source": "nvidia-smi",
                        }
                        nv_list.append(item)
                        nv_by_norm[re.sub(r"[^a-z0-9]+", "", parts[0].lower())] = item
        except Exception:
            pass

    gpus: list[dict] = []
    seen_norms: set[str] = set()
    if IS_WINDOWS:
        # 1) Primary zero-subprocess Windows DXGI probe (64-bit VRAM + real monitor output check; immune to runw.exe console handle issues!)
        for dg in _detect_gpus_from_dxgi():
            name = str(dg.get("name") or "").strip()
            norm = re.sub(r"[^a-z0-9]+", "", name.lower())
            if not norm or norm in seen_norms:
                continue
            seen_norms.add(norm)
            nv_match = nv_by_norm.get(norm) or next((v for k, v in nv_by_norm.items() if k and (k in norm or norm in k)), None)
            if nv_match:
                item = dict(nv_match, name=name, has_display=bool(dg.get("has_display")))
            else:
                item = dict(dg)
            gpus.append(item)
        # 2) Fallback PowerShell CIM + winreg only if DXGI returned nothing
        if not gpus:
            reg_vram = _read_winreg_gpu_vram_map()
            try:
                ps_cmd = (
                    "Get-CimInstance Win32_VideoController | Where-Object { $_.Name -and $_.Status -ne 'Error' } | "
                    "ForEach-Object { [PSCustomObject]@{ Name=$_.Name; AdapterRAM=$_.AdapterRAM } } | "
                    "ConvertTo-Json -Compress"
                )
                with _hp.isolated_child_dll_dir():
                    res = subprocess.run(
                        ["powershell.exe", "-NoProfile", "-InputFormat", "None", "-Command", ps_cmd],
                        stdin=subprocess.DEVNULL,
                        capture_output=True, text=True, encoding="utf-8", errors="ignore",
                        env=_hp.clean_subprocess_env(), timeout=12, creationflags=_NO_WIN,
                    )
                if res.returncode == 0 and res.stdout.strip():
                    raw = json.loads(res.stdout.strip())
                    for row in (raw if isinstance(raw, list) else [raw]):
                        name = str((row or {}).get("Name") or "").strip()
                        low = name.lower()
                        if not name or any(s in low for s in ("microsoft basic", "microsoft remote", "virtual")):
                            continue
                        norm = re.sub(r"[^a-z0-9]+", "", low)
                        if norm in seen_norms:
                            continue
                        seen_norms.add(norm)
                        nv_match = nv_by_norm.get(norm) or next((v for k, v in nv_by_norm.items() if k and (k in norm or norm in k)), None)
                        if nv_match:
                            gpus.append(dict(nv_match, name=name))
                            continue
                        qw_ram = int(reg_vram.get(low) or 0)
                        if qw_ram <= 0:
                            qw_ram = next((v for k, v in reg_vram.items() if norm and norm == re.sub(r"[^a-z0-9]+", "", k)), 0)
                        ad_ram = int((row or {}).get("AdapterRAM") or 0)
                        vram_b = qw_ram if qw_ram > 0 else ad_ram
                        vram_gb = round(vram_b / (1024 ** 3), 1) if vram_b > 0 else 0.0
                        gpus.append({
                            "name": name, "vendor": _gpu_vendor(name),
                            "vram_total_gb": vram_gb, "vram_free_gb": vram_gb,
                            "source": "windows-reg" if qw_ram > 0 else "wmi",
                        })
            except Exception:
                pass

    for item in nv_list:
        norm = re.sub(r"[^a-z0-9]+", "", item["name"].lower())
        if not any(norm in s or s in norm for s in seen_norms):
            seen_norms.add(norm)
            gpus.append(dict(item))
    for idx, g in enumerate(gpus):
        g.setdefault("device_id", f"Vulkan{idx}")
    return gpus


def _measure_model_total_bytes(mpath: Path) -> int:
    """Return total byte size of a GGUF model, summing all sibling shards for split models (e.g. -00001-of-00002)."""
    try:
        if not mpath.is_file():
            return 0
        m = _SHARD_RE.search(mpath.stem)
        if m:
            prefix = mpath.stem[: m.start()]
            shards = [p for p in mpath.parent.glob(f"{prefix}-*-of-*.gguf") if p.is_file()]
            if shards:
                return sum(p.stat().st_size for p in shards)
        return mpath.stat().st_size
    except OSError:
        return 0


def pick_best_local_model(portable_root: Path | None = None) -> dict | None:
    """Scan <root>\\LocalLLM\\models for .gguf files and select the best full-VRAM-first fit for the user's hardware."""
    root = Path(portable_root) if portable_root else _IDE_ROOT
    mdir = models_dir(root)
    if not mdir.is_dir():
        return None
    ggufs = sorted(
        [
            p for p in mdir.rglob("*.gguf")
            if p.is_file()
            and "mmproj" not in p.name.lower()
            and not ((m := _SHARD_RE.search(p.stem)) and int(m.group(1)) > 1)
        ],
        key=_measure_model_total_bytes,
    )
    if not ggufs:
        return None
    hw = detect_host_hardware(root)
    vram = float(hw.get("vram_gb") or hw.get("vram_total_gb") or 0.0)
    tot_ram = float(hw.get("ram_total_gb") or 16.0)
    avail_ram = float(hw.get("ram_avail_gb") or 8.0)
    vram_budget = (vram * 0.85) if vram >= 3.5 else 0.0
    ram_budget = max(3.0, min(tot_ram * 0.65, max(avail_ram, tot_ram * 0.50)))
    # Prefer models that fit 100% in GPU VRAM first; if none fit pure VRAM on a >=6 GB GPU, pick the smallest hybrid spillover
    gpu_fitting = [p for p in ggufs if vram_budget > 0 and (_measure_model_total_bytes(p) / (1024 ** 3)) * HEADROOM_FACTOR <= vram_budget]
    any_fitting = [p for p in ggufs if (_measure_model_total_bytes(p) / (1024 ** 3)) * HEADROOM_FACTOR <= max(vram_budget, ram_budget)]
    if gpu_fitting:
        best = gpu_fitting[-1]
    elif any_fitting:
        best = any_fitting[0] if vram >= 6.0 else any_fitting[-1]
    else:
        best = ggufs[0]
    sz = round(_measure_model_total_bytes(best) / (1024 ** 3), 2)
    rel_fn = str(best.relative_to(mdir)).replace("\\", "/")
    fit_note = "full GPU VRAM fit" if best in gpu_fitting else "host memory fit"
    return {
        "model": _strip_shard_suffix(best.stem),
        "filename": rel_fn,
        "path": str(best),
        "size_gb": sz,
        "base_url": f"http://127.0.0.1:{DEFAULT_PORT}/v1",
        "reason": f"Best local GGUF in LocalLLM\\models ({fit_note}, {sz} GB)",
    }


def _gpu_name_norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(name or "").lower())


def _detect_display_connected_gpu_norms() -> set[str]:
    """Return normalized names of physical GPUs currently attached to an active display (0 subprocesses)."""
    connected: set[str] = set()
    if IS_WINDOWS:
        try:
            import ctypes.wintypes as wt

            class _DISPLAY_DEVICEW(ctypes.Structure):
                _fields_ = [
                    ("cb", wt.DWORD), ("DeviceName", wt.WCHAR * 32), ("DeviceString", wt.WCHAR * 128),
                    ("StateFlags", wt.DWORD), ("DeviceID", wt.WCHAR * 128), ("DeviceKey", wt.WCHAR * 128),
                ]

            dd = _DISPLAY_DEVICEW()
            dd.cb = ctypes.sizeof(dd)
            i = 0
            while ctypes.windll.user32.EnumDisplayDevicesW(None, i, ctypes.byref(dd), 0):
                i += 1
                if not (int(dd.StateFlags) & 0x00000001):  # DISPLAY_DEVICE_ATTACHED_TO_DESKTOP
                    continue
                ds = str(dd.DeviceString or "").strip()
                low = ds.lower()
                if not ds or any(s in low for s in ("microsoft remote", "microsoft basic", "virtual")):
                    continue
                connected.add(_gpu_name_norm(ds))
        except Exception:
            pass
    return connected


def _gpu_avail_vram_gb(g: dict) -> float:
    """Return available (free) VRAM in GB, falling back to total VRAM when free is unknown."""
    free = float(g.get("vram_free_gb") or 0.0)
    tot = float(g.get("vram_total_gb") or 0.0)
    return free if free > 0.0 else tot


def pick_default_gpu(gpus: list[dict] | None) -> dict | None:
    """Pick the best default GPU: most available VRAM, preferring a headless GPU (not connected to a display)."""
    items = [g for g in (gpus or []) if isinstance(g, dict)]
    if not items:
        return None
    if len(items) == 1:
        return items[0]
    max_avail = max(_gpu_avail_vram_gb(g) for g in items)
    # Within 15% of highest available VRAM, strongly prefer a GPU not connected to a display.
    band_floor = max_avail * 0.85
    in_band = [g for g in items if _gpu_avail_vram_gb(g) >= band_floor] or items
    return max(
        in_band,
        key=lambda g: (
            0 if bool(g.get("has_display")) else 1,
            _gpu_avail_vram_gb(g),
            float(g.get("vram_total_gb") or 0.0),
        ),
    )


def detect_all_gpus(portable_root: Path | None = None) -> list[dict]:
    """Return all usable GPUs, merging live `llama-server --list-devices` with OS/registry detection so no GPU is missed."""
    llama_gpus = _detect_gpus_from_llama_server(portable_root)
    os_gpus = _detect_gpus_from_os()
    if not llama_gpus:
        merged = [dict(g) for g in os_gpus]
    else:
        merged = [dict(g) for g in llama_gpus]
        seen_norms = [_gpu_name_norm(g.get("name", "")) for g in merged]
        next_vk = len(merged)
        for og in os_gpus:
            on = _gpu_name_norm(og.get("name", ""))
            if not on:
                continue
            if any(on == sn or (len(on) >= 5 and (on in sn or sn in on)) for sn in seen_norms if sn):
                continue
            item = dict(og)
            if not str(item.get("device_id") or "").strip() or any(
                str(m.get("device_id") or "").lower() == str(item.get("device_id") or "").lower() for m in merged
            ):
                item["device_id"] = f"Vulkan{next_vk}"
                next_vk += 1
            merged.append(item)
            seen_norms.append(on)
    disp_norms = _detect_display_connected_gpu_norms()
    for og in os_gpus:
        if og.get("has_display"):
            on = _gpu_name_norm(og.get("name", ""))
            if on:
                disp_norms.add(on)
    for g in merged:
        gn = _gpu_name_norm(g.get("name", ""))
        g["has_display"] = bool(
            g.get("has_display")
            or (gn and any(gn == dn or (len(gn) >= 5 and (gn in dn or dn in gn)) for dn in disp_norms if dn))
        )
    return merged


def _detect_gpu(portable_root: Path | None = None) -> dict:
    """Return the best default GPU summary dict (most available VRAM, preferably headless)."""
    best = pick_default_gpu(detect_all_gpus(portable_root))
    if best:
        return {
            "gpu_name": best["name"], "gpu_vendor": best["vendor"],
            "vram_total_gb": best["vram_total_gb"], "vram_free_gb": best["vram_free_gb"],
            "has_display": bool(best.get("has_display")),
        }
    return {"gpu_name": "None / CPU Only", "gpu_vendor": "CPU", "vram_total_gb": 0.0, "vram_free_gb": 0.0, "has_display": False}


def detect_host_hardware(portable_root: Path | None = None) -> dict:
    """Detect host OS, architecture, RAM, all GPUs/VRAM, and recommended llama.cpp backend."""
    ram_total, ram_avail = _detect_ram_gb()
    gpus = detect_all_gpus(portable_root)
    best = pick_default_gpu(gpus)
    if best:
        gpu = {
            "gpu_name": best["name"], "gpu_vendor": best["vendor"],
            "vram_total_gb": best["vram_total_gb"], "vram_free_gb": best["vram_free_gb"],
        }
    else:
        gpu = {"gpu_name": "None / CPU Only", "gpu_vendor": "CPU", "vram_total_gb": 0.0, "vram_free_gb": 0.0}
    arch_raw = platform.machine().lower()
    arch = "arm64" if ("arm" in arch_raw or "aarch64" in arch_raw) else "x64"
    has_gpu = gpu["gpu_vendor"] in ("NVIDIA", "AMD", "Intel") and gpu["vram_total_gb"] >= 2.0
    rec_backend = "vulkan" if (IS_WINDOWS and (has_gpu or arch == "x64")) else "cpu"
    return {
        "os": platform.system(),
        "arch": arch,
        "ram_total_gb": ram_total,
        "ram_avail_gb": ram_avail,
        "gpu_name": gpu["gpu_name"],
        "gpu_vendor": gpu["gpu_vendor"],
        "vram_total_gb": gpu["vram_total_gb"],
        "vram_free_gb": gpu["vram_free_gb"],
        "gpus": gpus,
        "recommended_backend": rec_backend,
    }


def build_gpu_selector_options(gpus: list[dict]) -> list[dict]:
    """Build selectable GPU options for llama.cpp (individual GPUs, All GPUs when >=2, CPU Only)."""
    opts: list[dict] = []
    multi = len(gpus or []) >= 2
    for g in gpus or []:
        dev_id = str(g.get("device_id") or "").strip()
        name = str(g.get("name") or "GPU").strip()
        tot = float(g.get("vram_total_gb") or 0.0)
        free = float(g.get("vram_free_gb") or tot)
        has_disp = bool(g.get("has_display"))
        free_note = f", {free:.1f} GB free" if (g.get("source") in ("llama-server", "nvidia-smi") and free > 0) else ""
        disp_note = (", Display" if has_disp else ", Dedicated") if multi else ""
        opts.append({
            "id": dev_id,
            "label": f"{dev_id} — {name} ({tot:.1f} GB VRAM{free_note}{disp_note})",
            "gpu_name": name,
            "gpu_vendor": str(g.get("vendor") or _gpu_vendor(name)),
            "vram_total_gb": tot,
            "vram_free_gb": free,
            "has_display": has_disp,
        })
    if multi:
        tot_all = round(sum(float(g.get("vram_total_gb") or 0.0) for g in gpus), 1)
        free_all = round(sum(float(g.get("vram_free_gb") or 0.0) for g in gpus), 1)
        opts.append({
            "id": "all",
            "label": f"All GPUs ({tot_all:.1f} GB combined VRAM — split layers)",
            "gpu_name": "All GPUs (" + " + ".join(str(g.get("name") or "") for g in gpus) + ")",
            "gpu_vendor": "Multi",
            "vram_total_gb": tot_all,
            "vram_free_gb": free_all,
            "has_display": False,
        })
    opts.append({
        "id": "none",
        "label": "CPU Only (No GPU Offload)",
        "gpu_name": "CPU Only",
        "gpu_vendor": "CPU",
        "vram_total_gb": 0.0,
        "vram_free_gb": 0.0,
        "has_display": False,
    })
    return opts


def resolve_selected_gpu(hw: dict, manifest: dict | None = None) -> dict:
    """Resolve the active GPU option from manifest, defaulting to most available VRAM + preferably no display."""
    opts = build_gpu_selector_options(hw.get("gpus") or [])
    saved = str((manifest or {}).get("gpu_device") or "").strip()
    if saved:
        hit = next((o for o in opts if o["id"].lower() == saved.lower()), None)
        if hit:
            return hit
    gpu_opts = [o for o in opts if o["id"] not in ("all", "none")]
    best = pick_default_gpu(gpu_opts)
    return best if best is not None else opts[-1]


def hardware_for_gpu_option(hw: dict, gpu_opt: dict) -> dict:
    """Return a hardware dict scoped to the selected GPU option for live model-fit evaluation."""
    scoped = dict(hw)
    scoped["gpu_name"] = gpu_opt.get("gpu_name") or hw.get("gpu_name") or "CPU Only"
    scoped["gpu_vendor"] = gpu_opt.get("gpu_vendor") or "CPU"
    scoped["vram_total_gb"] = float(gpu_opt.get("vram_total_gb") or 0.0)
    scoped["vram_free_gb"] = float(gpu_opt.get("vram_free_gb") or 0.0)
    return scoped


apply_gpu_selection_to_hw = hardware_for_gpu_option


def build_llama_device_args(gpu_device: str, gpus: list[dict] | None = None) -> list[str]:
    """Build llama-server CLI device offloading flags for the selected GPU choice."""
    sel = (gpu_device or "").strip()
    low = sel.lower()
    if low == "none":
        return ["--device", "none", "-ngl", "0"]
    gpu_list = list(gpus or [])
    if low == "all":
        if len(gpu_list) >= 2:
            ordered = sorted(gpu_list, key=lambda g: float(g.get("vram_total_gb") or 0.0), reverse=True)
            devs = ",".join(str(g["device_id"]) for g in ordered if g.get("device_id"))
            if devs:
                return ["--device", devs, "--split-mode", "layer", "-ngl", "auto"]
        elif len(gpu_list) == 1 and gpu_list[0].get("device_id"):
            return ["--device", str(gpu_list[0]["device_id"]), "-ngl", "auto"]
        return ["-ngl", "auto"]
    if sel:
        return ["--device", sel, "-ngl", "auto"]
    if gpu_list:
        best = max(gpu_list, key=lambda g: float(g.get("vram_total_gb") or 0.0))
        if best.get("device_id"):
            return ["--device", str(best["device_id"]), "-ngl", "auto"]
    return ["-ngl", "auto"]


def set_gpu_device(portable_root: Path, gpu_device: str, gpu_label: str = "") -> dict:
    """Persist the user's selected llama.cpp GPU device in PortableLLM\\manifest.json."""
    save_manifest(portable_root, {"gpu_device": (gpu_device or "").strip(), "gpu_label": (gpu_label or "").strip()})
    return load_manifest(portable_root)


def evaluate_model_fit(model: dict, hw: dict) -> dict:
    """Evaluate how well a GGUF model fits host VRAM and System RAM using the 1.2x headroom rule."""
    size_gb = float(model.get("size_gb") or 0.0)
    req_mem = round(size_gb * HEADROOM_FACTOR + 0.6, 2)
    vram = float(hw.get("vram_total_gb") or 0.0)
    ram = float(hw.get("ram_total_gb") or 0.0)
    min_ram = float(model.get("min_ram_gb") or req_mem)
    usable_ram = max(0.0, ram - 2.5)

    if vram >= req_mem:
        return {"fits": True, "fit_code": "gpu_fast", "fit_label": "GPU Fast", "req_gb": req_mem}
    if vram >= 2.0 and (vram + usable_ram) >= req_mem and ram >= min_ram:
        return {"fits": True, "fit_code": "hybrid", "fit_label": "Hybrid GPU+RAM", "req_gb": req_mem}
    if usable_ram >= req_mem and ram >= min_ram:
        return {"fits": True, "fit_code": "cpu_only", "fit_label": "CPU Only", "req_gb": req_mem}
    return {"fits": False, "fit_code": "too_large", "fit_label": f"Exceeds Memory (needs ~{req_mem:.1f} GB)", "req_gb": req_mem}


def get_model_hf_url(entry: dict | None) -> str:
    """Return the Hugging Face model page URL for a catalog or search entry (or '' if local-only)."""
    if not isinstance(entry, dict):
        return ""
    repo = str(entry.get("repo") or "").strip().strip("/")
    if repo and "/" in repo:
        return f"https://huggingface.co/{urllib.parse.quote(repo, safe='/')}"
    return ""


def get_compatible_models(hw: dict, include_oversized: bool = False) -> list[dict]:
    """Return catalog models annotated with hardware fit badges, optionally filtering oversized models."""
    out: list[dict] = []
    for m in MODEL_CATALOG:
        row = dict(m)
        row.update(evaluate_model_fit(m, hw))
        if include_oversized or row["fits"]:
            out.append(row)
    return out


_HF_QUANT_RE = re.compile(r"(UD-[A-Z0-9_]+|IQ[1-4]_[A-Z0-9]+|Q[2-8]_[A-Z0-9_]+|BF16|F16)", re.I)
_HF_SHARD_RE = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.I)
_HF_SIDECAR_RE = re.compile(r"(?:^mtp[-_.]|[-_.](?:draft|lora|adapter|imatrix)(?:[-_.]|$))", re.I)
_HF_QUANT_PRIORITY = ("Q4_K_M", "UD-Q4_K_M", "UD-Q4_K_XL", "Q5_K_M", "Q6_K", "IQ4_XS", "Q4_K_S", "Q4_0", "Q8_0", "Q3_K_M")
_HF_TRUSTED_ORGS = frozenset({
    "unsloth", "bartowski", "ggml-org", "qwen", "mistralai", "google", "lmstudio-community", "mlx-community",
})
_HF_NOISE_RE = re.compile(
    r"(?i)(?:uncensored|abliterat|heretic|roleplay|nsfw|erotica|whisper|embed|rerank|bge-|tts|kokoro|orpheus|audio|speech|ocr|vision-only|flux|sdxl|diffusion|draft|mtp)"
)


def classify_hardware_tier(hw: dict | None) -> dict:
    """Classify host hardware into a dynamic memory budget for zero-hardcode live model selection."""
    info = hw if isinstance(hw, dict) else {}
    ram = float(info.get("ram_total_gb") or info.get("ram_gb") or 16.0)
    vram = float(info.get("vram_total_gb") or info.get("vram_gb") or 0.0)
    os_name = str(info.get("os") or sys.platform).lower()
    gpu_name = str(info.get("gpu_name") or "").lower()
    is_mac = "darwin" in os_name or "mac" in os_name or "apple" in gpu_name
    is_unified = is_mac or (vram <= 0.0) or any(k in gpu_name for k in ("radeon(tm) graphics", "iris", "uhd graphics", "arc graphics", "apple"))

    if is_unified:
        if ram < 14.0:
            tier, imin, imax, hmax, p_moe = "Compact Laptop", 1.5, 4.2, 5.2, False
        elif ram < 21.0:
            tier, imin, imax, hmax, p_moe = "Entry Unified", 4.5, 8.5, 10.5, False
        elif ram < 29.0:
            tier, imin, imax, hmax, p_moe = "Mid Unified (24 GB)", 8.0, 15.5, 17.5, False
        elif ram < 44.0:
            tier, imin, imax, hmax, p_moe = "32 GB Unified / Modern iGPU", 12.0, 19.5, 22.0, True
        else:
            tier, imin, imax, hmax, p_moe = "High Unified Workstation", 15.0, 40.0, 48.0, True
    else:
        if vram >= 22.0 and (ram >= 44.0 or vram >= 40.0):
            tier, imin, imax, hmax, p_moe = "High VRAM Workstation", 15.0, 40.0, 48.0, True
        elif vram >= 11.0 and ram >= 48.0:
            tier, imin, imax, hmax, p_moe = "Hybrid Sweet Spot Desktop", 14.0, 38.0, 42.0, True
        elif vram >= 7.0 and ram >= 28.0:
            tier, imin, imax, hmax, p_moe = "Hybrid Entry Desktop", 10.0, 20.0, 22.0, True
        elif vram >= 7.0:
            tier, imin, imax, hmax, p_moe = "Small GPU Desktop", 4.0, 8.5, 10.5, False
        else:
            tier, imin, imax, hmax, p_moe = "Compact GPU / Laptop", 1.5, 4.2, 5.5, False

    return {
        "tier": tier,
        "is_unified": is_unified,
        "ram_gb": round(ram, 1),
        "vram_gb": round(vram, 1),
        "ideal_min_gb": imin,
        "ideal_max_gb": imax,
        "hard_max_gb": hmax,
        "prefer_moe": p_moe,
        "summary": f"{tier} ({ram:.0f} GB RAM" + (f" + {vram:.0f} GB VRAM" if (vram > 0 and not is_unified) else "") + f" -> target {imin:.0f}-{imax:.0f} GB models)",
    }


def _is_non_standalone_gguf(rel_path: str, *, allow_shards: bool = False) -> bool:
    """Return True for non-standalone sidecar GGUFs (mmproj, mtp-*, MTP/*, draft, lora; optionally split shards)."""
    norm = (rel_path or "").replace("\\", "/").strip("/")
    fname = Path(norm).name
    low = fname.lower()
    if not low.endswith(".gguf"):
        return True
    if "mmproj" in low:
        return True
    if (not allow_shards) and _HF_SHARD_RE.search(low):
        return True
    if "/mtp/" in f"/{norm.lower()}" or _HF_SIDECAR_RE.search(Path(low).stem):
        return True
    return False


def _extract_quant_tag(filename: str) -> str:
    m = _HF_QUANT_RE.search(filename or "")
    return m.group(1).upper() if m else "GGUF"


def _quant_rank(quant: str) -> int:
    q = (quant or "").upper()
    try:
        return _HF_QUANT_PRIORITY.index(q)
    except ValueError:
        return len(_HF_QUANT_PRIORITY) + 1


def search_huggingface_gguf_repos(
    query: str,
    sort: str = "downloads",
    limit: int = 10,
    timeout: float = 20.0,
) -> list[dict]:
    """Search Hugging Face Hub live for GGUF model repositories (AV-safe)."""
    q = (query or "").strip()
    sort_key = sort if sort in ("downloads", "trendingScore", "lastModified", "likes") else "downloads"
    params = f"filter=gguf&sort={urllib.parse.quote(sort_key)}&direction=-1&limit={max(1, min(30, int(limit)))}"
    if q:
        params = f"search={urllib.parse.quote(q)}&" + params
    url = f"https://huggingface.co/api/models?{params}"
    raw = si.http_get_json(url, headers=_UA, timeout=timeout)
    out: list[dict] = []
    for row in raw or []:
        if not isinstance(row, dict):
            continue
        rid = str(row.get("id") or row.get("modelId") or "").strip()
        if not rid or row.get("gated"):
            continue
        out.append({
            "repo": rid,
            "downloads": int(row.get("downloads") or 0),
            "likes": int(row.get("likes") or 0),
            "trending": float(row.get("trendingScore") or 0.0),
        })
    return out


def list_huggingface_repo_ggufs(
    repo_id: str,
    hw: dict | None = None,
    include_oversized: bool = False,
    downloads: int = 0,
    timeout: float = 20.0,
) -> list[dict]:
    """Inspect a Hugging Face repo's single-file .gguf assets with exact byte sizes and hardware fit."""
    rid = (repo_id or "").strip().strip("/")
    if not rid or "/" not in rid:
        raise ValueError("Repository ID must be in 'owner/repo' format.")
    enc_repo = urllib.parse.quote(rid, safe="/")
    tree = None
    for suffix in ("?recursive=true", ""):
        try:
            tree = si.http_get_json(
                f"https://huggingface.co/api/models/{enc_repo}/tree/main{suffix}",
                headers=_UA,
                timeout=timeout,
            )
            if isinstance(tree, list):
                break
        except Exception:
            continue
    if not isinstance(tree, list):
        return []

    out: list[dict] = []
    seen_fn: set[str] = set()
    shard_groups: dict[str, list[dict]] = {}
    for node in tree:
        if not isinstance(node, dict) or node.get("type") != "file":
            continue
        rel_path = str(node.get("path") or "").strip()
        fname = Path(rel_path).name
        low = fname.lower()
        if _is_non_standalone_gguf(rel_path, allow_shards=True):
            continue
        lfs = node.get("lfs") if isinstance(node.get("lfs"), dict) else {}
        sz_bytes = int(lfs.get("size") or node.get("size") or 0)
        if sz_bytes <= 0:
            continue
        m_sh = _HF_SHARD_RE.search(fname)
        if m_sh:
            idx_s, tot_s = int(m_sh.group(1)), int(m_sh.group(2))
            g_key = f"{Path(rel_path).parent.as_posix().lower()}::{fname[:m_sh.start()].lower()}::{tot_s}"
            shard_groups.setdefault(g_key, []).append({
                "idx": idx_s, "total": tot_s, "rel_path": rel_path, "fname": fname, "size_bytes": sz_bytes,
            })
            continue
        if low in seen_fn:
            continue
        seen_fn.add(low)
        size_gb = round(sz_bytes / (1024 ** 3), 2)
        quant = _extract_quant_tag(fname)
        enc_path = urllib.parse.quote(rel_path, safe="/")
        alias = re.sub(r"[^A-Za-z0-9._-]+", "-", Path(fname).stem).strip("-").lower()[:64]
        dl_txt = f" | {downloads:,} downloads" if downloads > 0 else ""
        entry = {
            "id": f"hf::{rid}::{fname}",
            "name": f"{rid} [{quant}]",
            "alias": alias or Path(fname).stem.lower(),
            "tier": quant,
            "params": quant,
            "size_gb": size_gb,
            "min_ram_gb": round(size_gb * HEADROOM_FACTOR + 1.5, 1),
            "ctx_default": DEFAULT_CTX_SIZE,
            "repo": rid,
            "filename": fname,
            "url": f"https://huggingface.co/{enc_repo}/resolve/main/{enc_path}",
            "notes": f"Hugging Face: {rid} ({fname}, {size_gb:.2f} GB{dl_txt}).",
            "downloads": downloads,
            "source": "huggingface",
        }
        if hw is not None:
            entry.update(evaluate_model_fit(entry, hw))
            if not include_oversized and not entry["fits"]:
                continue
        out.append(entry)

    # Assemble complete multi-shard GGUF sets (e.g. 00001-of-00002 + 00002-of-00002) with true summed size_gb
    for _gk, parts in shard_groups.items():
        parts.sort(key=lambda x: x["idx"])
        tot_expected = int(parts[0]["total"])
        if len(parts) != tot_expected or parts[0]["idx"] != 1:
            continue
        first_fn = parts[0]["fname"]
        total_bytes = sum(int(p["size_bytes"]) for p in parts)
        size_gb = round(total_bytes / (1024 ** 3), 2)
        quant = _extract_quant_tag(first_fn)
        clean_stem = _HF_SHARD_RE.sub("", first_fn)
        alias = re.sub(r"[^A-Za-z0-9._-]+", "-", clean_stem).strip("-").lower()[:64]
        repo_subdir = re.sub(r"[^A-Za-z0-9._-]+", "_", rid.replace("/", "_")).strip("_") or "sharded_model"
        shard_list = [
            {
                "filename": f"{repo_subdir}/{p['fname']}",
                "url": f"https://huggingface.co/{enc_repo}/resolve/main/{urllib.parse.quote(p['rel_path'], safe='/')}",
                "size_bytes": int(p["size_bytes"]),
            }
            for p in parts
        ]
        dl_txt = f" | {downloads:,} downloads" if downloads > 0 else ""
        entry = {
            "id": f"hf::{rid}::{first_fn}",
            "name": f"{rid} [{quant}, {tot_expected} shards]",
            "alias": alias or clean_stem.lower(),
            "tier": quant,
            "params": quant,
            "size_gb": size_gb,
            "min_ram_gb": round(size_gb * HEADROOM_FACTOR + 1.5, 1),
            "ctx_default": DEFAULT_CTX_SIZE,
            "repo": rid,
            "filename": shard_list[0]["filename"],
            "url": shard_list[0]["url"],
            "shard_files": shard_list,
            "notes": f"Hugging Face: {rid} ({tot_expected} shards, {size_gb:.2f} GB total{dl_txt}).",
            "downloads": downloads,
            "source": "huggingface",
        }
        if hw is not None:
            entry.update(evaluate_model_fit(entry, hw))
            if not include_oversized and not entry["fits"]:
                continue
        out.append(entry)

    out.sort(key=lambda e: (_quant_rank(e["tier"]), e["size_gb"], e["filename"].lower()))
    return out


def search_huggingface_gguf_models(
    query: str,
    hw: dict | None = None,
    sort: str = "downloads",
    limit: int = 8,
    include_oversized: bool = False,
    max_quants_per_repo: int = 2,
) -> list[dict]:
    """Search Hugging Face live and return hardware-fit-annotated single-file GGUF entries.

    If `query` is a direct `owner/repo` ID, returns all single-file quantizations in that repo.
    Otherwise searches matching GGUF repos and picks the best-ranked quantizations per repo.
    """
    q = (query or "").strip()
    if "/" in q and " " not in q and len(q.split("/")) == 2:
        return list_huggingface_repo_ggufs(q, hw=hw, include_oversized=include_oversized)

    repos = search_huggingface_gguf_repos(q, sort=sort, limit=limit)
    if not repos:
        return []

    def _fetch_one(rinfo: dict) -> list[dict]:
        try:
            items = list_huggingface_repo_ggufs(
                rinfo["repo"], hw=hw, include_oversized=include_oversized,
                downloads=rinfo["downloads"], timeout=15.0,
            )
            return items[:max(1, int(max_quants_per_repo))]
        except Exception:
            return []

    results: list[dict] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(repos))) as pool:
        for batch in pool.map(_fetch_one, repos):
            results.extend(batch)
    return results


def _score_live_model_for_tier(entry: dict, tier_info: dict) -> float:
    """Rank a live-discovered Hugging Face GGUF candidate dynamically for the detected hardware tier."""
    sz = float(entry.get("size_gb") or 0.0)
    imin = float(tier_info.get("ideal_min_gb") or 2.0)
    imax = float(tier_info.get("ideal_max_gb") or 10.0)
    hmax = float(tier_info.get("hard_max_gb") or 12.0)
    if sz <= 0.4 or sz > hmax:
        return -1e9

    repo_low = str(entry.get("repo") or "").lower()
    fn_low = str(entry.get("filename") or "").lower()
    quant_up = str(entry.get("tier") or "").upper()
    org = repo_low.split("/", 1)[0] if "/" in repo_low else ""
    if _HF_NOISE_RE.search(repo_low) or _HF_NOISE_RE.search(fn_low):
        return -1e9
    # Avoid ultra-low 1-bit/2-bit/IQ3_XXS quants for auto-recommendations (poor Cline JSON/MCP tool-calling)
    if re.search(r"(?:IQ[12]_|Q2_|IQ3_XXS|IQ3_XS)", quant_up):
        return -1e9

    if imin <= sz <= imax:
        mid = (imin + imax) / 2.0
        span = max(1.0, (imax - imin) / 2.0)
        size_score = 45.0 - 8.0 * abs(sz - mid) / span + (4.0 * (sz - imin) / max(1.0, imax - imin))
    elif sz < imin:
        size_score = max(5.0, 30.0 - 5.0 * (imin - sz))
    else:
        size_score = max(10.0, 32.0 - 8.0 * (sz - imax))

    q_rank = _quant_rank(str(entry.get("tier") or ""))
    quant_score = max(0.0, 12.0 - 2.0 * q_rank)
    trust_score = 12.0 if org in _HF_TRUSTED_ORGS else 0.0
    is_moe = bool(re.search(r"[-_]a\d+b|moe", repo_low))
    moe_score = (8.0 if tier_info.get("prefer_moe") else 2.0) if is_moe else 0.0
    agent_score = 0.0
    if any(k in repo_low for k in ("coder", "devstral", "qwen", "gemma", "deepseek", "llama", "codestral", "mistral")):
        agent_score += 8.0
    if any(k in repo_low for k in ("coder", "devstral", "instruct")):
        agent_score += 4.0

    import math
    dls = max(0, int(entry.get("downloads") or 0))
    pop_score = min(15.0, math.log10(dls + 10) * 2.1)
    trend_score = min(8.0, float(entry.get("trending") or 0.0) * 0.2)
    return round(size_score + quant_score + trust_score + moe_score + agent_score + pop_score + trend_score, 2)


def discover_recommended_models_for_hardware(
    hw: dict | None,
    *,
    limit: int = 8,
    timeout: float = 12.0,
    allow_network: bool = True,
) -> tuple[dict, list[dict], bool]:
    """Live-query Hugging Face Hub (zero hard-coded model list) and rank best GGUF fits for detected hardware."""
    tier_info = classify_hardware_tier(hw)
    if not allow_network:
        fallback = get_compatible_models(hw or {}, include_oversized=False)
        return tier_info, fallback[:limit], False

    raw_repos: dict[str, dict] = {}
    queries = (("", "trendingScore", 24), ("", "downloads", 24), ("coder", "downloads", 12))

    def _q_one(args: tuple[str, str, int]) -> list[dict]:
        q_s, sort_s, lim_s = args
        try:
            return search_huggingface_gguf_repos(q_s, sort=sort_s, limit=lim_s, timeout=timeout)
        except Exception:
            return []

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            for batch in pool.map(_q_one, queries):
                for r in batch:
                    rid = str(r.get("repo") or "").strip()
                    if not rid or _HF_NOISE_RE.search(rid):
                        continue
                    org = rid.lower().split("/", 1)[0] if "/" in rid else ""
                    if org not in _HF_TRUSTED_ORGS:
                        continue
                    prev = raw_repos.get(rid)
                    if prev is None or int(r.get("downloads") or 0) > int(prev.get("downloads") or 0):
                        raw_repos[rid] = r
    except Exception:
        raw_repos = {}

    if not raw_repos:
        fallback = get_compatible_models(hw or {}, include_oversized=False)
        return tier_info, fallback[:limit], False

    top_repos = sorted(
        raw_repos.values(),
        key=lambda x: (float(x.get("trending") or 0.0) * 50000 + int(x.get("downloads") or 0)),
        reverse=True,
    )[:18]

    def _inspect(rinfo: dict) -> dict | None:
        try:
            ggufs = list_huggingface_repo_ggufs(
                rinfo["repo"], hw=hw, include_oversized=True,
                downloads=int(rinfo.get("downloads") or 0), timeout=timeout,
            )
            best_e: dict | None = None
            best_sc = -1e9
            for e in ggufs:
                e["trending"] = float(rinfo.get("trending") or 0.0)
                sc = _score_live_model_for_tier(e, tier_info)
                if sc > best_sc:
                    best_sc = sc
                    best_e = e
            if best_e is not None and best_sc > 0:
                best_e["hw_score"] = best_sc
                return best_e
        except Exception:
            return None
        return None

    picked: list[dict] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, max(1, len(top_repos)))) as pool:
        for res in pool.map(_inspect, top_repos):
            if res is not None:
                picked.append(res)

    picked.sort(key=lambda e: (float(e.get("hw_score") or 0.0), int(e.get("downloads") or 0)), reverse=True)
    picked = picked[:max(1, int(limit))]
    if picked:
        picked[0]["best_match"] = True
        return tier_info, picked, True
    fallback = get_compatible_models(hw or {}, include_oversized=False)
    return tier_info, fallback[:limit], False


def resolve_user_gguf_input(raw_input: str, hw: dict | None = None) -> dict:
    """Resolve a user-supplied local .gguf path, direct .gguf URL, Hugging Face repo URL, or owner/repo ID."""
    s = (raw_input or "").strip().strip('"').strip("'")
    if not s:
        raise ValueError("Enter a .gguf file path, direct download URL, or Hugging Face owner/repo.")
    local_p = Path(s)
    if local_p.is_file() and local_p.suffix.lower() == ".gguf":
        return {
            "source": "local_file",
            "local_path": str(local_p.resolve()),
            "filename": local_p.name,
            "name": _strip_shard_suffix(local_p.stem),
            "alias": _strip_shard_suffix(local_p.stem),
            "size_gb": round(local_p.stat().st_size / (1024 ** 3), 2),
        }
    m_hf_repo = re.match(r"^https?://(?:www\.)?huggingface\.co/([^/\s]+/[^/\s?#]+?)(?:/tree/[^/\s?#]+)?/?$", s, re.I)
    if m_hf_repo or ("/" in s and " " not in s and not s.lower().startswith(("http://", "https://")) and len(s.split("/")) == 2):
        rid = m_hf_repo.group(1) if m_hf_repo else s
        ggufs = list_huggingface_repo_ggufs(rid, hw=hw, include_oversized=True)
        if not ggufs:
            raise ValueError(f"No GGUF model files found in Hugging Face repo '{rid}'.")
        tier_info = classify_hardware_tier(hw)
        fitting = [g for g in ggufs if float(g.get("size_gb") or 0.0) <= float(tier_info["hard_max_gb"])]
        return dict((fitting or ggufs)[0])
    if s.lower().startswith(("http://", "https://")):
        fname = Path(urllib.parse.urlparse(s).path).name or "model.gguf"
        if not fname.lower().endswith(".gguf"):
            fname += ".gguf"
        return {
            "source": "direct_url",
            "filename": fname,
            "url": s,
            "name": _strip_shard_suffix(Path(fname).stem),
            "alias": _strip_shard_suffix(Path(fname).stem),
            "size_gb": 0.0,
        }
    raise ValueError("Input must be an existing .gguf file path, direct .gguf URL, or Hugging Face owner/repo.")


def _asset_pattern(backend: str = "vulkan", os_name: str | None = None, arch: str = "x64") -> re.Pattern[str]:
    sys_name = (os_name or platform.system()).lower()
    bk = (backend or "vulkan").strip().lower()
    if "win" in sys_name:
        variant = "cpu" if bk == "cpu" else "vulkan"
        return re.compile(rf"^llama-b\d+-bin-win-{re.escape(variant)}-{re.escape(arch)}\.zip$", re.I)
    if "darwin" in sys_name or "mac" in sys_name:
        return re.compile(rf"^llama-b\d+-bin-macos-{re.escape(arch)}\.(zip|tar\.gz)$", re.I)
    return re.compile(rf"^llama-b\d+-bin-ubuntu-{re.escape(arch)}\.(zip|tar\.gz)$", re.I)


def resolve_llama_release_asset(
    backend: str = "vulkan",
    releases: list[dict] | None = None,
    os_name: str | None = None,
    arch: str = "x64",
) -> tuple[str, str, str]:
    """Find newest ggml-org/llama.cpp release containing a matching portable binary archive.

    Scans recent releases rather than /releases/latest because version tags like v1.1.0
    may contain only nightly-tag.txt while binaries live on rolling bNNNNN releases.
    """
    if releases is None:
        releases = si.http_get_json(
            "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=12",
            headers=_UA,
            timeout=20,
        )

    pat = _asset_pattern(backend=backend, os_name=os_name, arch=arch)
    fallback_pat = _asset_pattern(backend="cpu", os_name=os_name, arch=arch)

    for rel in releases or []:
        if rel.get("draft"):
            continue
        for a in rel.get("assets") or []:
            name = str(a.get("name") or "")
            url = str(a.get("browser_download_url") or "")
            if url and pat.search(name):
                return str(rel.get("tag_name") or ""), name, url

    if backend != "cpu":
        for rel in releases or []:
            if rel.get("draft"):
                continue
            for a in rel.get("assets") or []:
                name = str(a.get("name") or "")
                url = str(a.get("browser_download_url") or "")
                if url and fallback_pat.search(name):
                    return str(rel.get("tag_name") or ""), name, url

    raise RuntimeError(f"No matching llama.cpp portable binary asset found for {os_name or platform.system()}/{arch}/{backend}.")


def _download_file(
    url: str,
    dest: Path,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
    timeout: int = 30,
) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if IS_WINDOWS and si._is_external_https(url) and si._find_system_curl():
        return si._curl_download_file(
            url, dest, headers=_UA, progress_cb=progress_cb,
            cancel_event=cancel_event, timeout=max(1800, int(timeout) * 40),
        )
    part = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers=_UA)
    done = 0
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            with part.open("wb") as fh:
                while True:
                    if cancel_event and cancel_event.is_set():
                        raise RuntimeError("Download cancelled by user.")
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    fh.write(chunk)
                    done += len(chunk)
                    if progress_cb:
                        progress_cb(done, total)
        part.replace(dest)
        return dest
    except Exception:
        try:
            if part.exists():
                part.unlink()
        except OSError:
            pass
        if si._is_external_https(url) and si._find_system_curl():
            return si._curl_download_file(
                url, dest, headers=_UA, progress_cb=progress_cb,
                cancel_event=cancel_event, timeout=max(1800, int(timeout) * 40),
            )
        raise


def register_portable_ddg_mcp(portable_root: Path, data_dir: Path | None = None) -> Path:
    """Wire Cline's 'duckduckgo' MCP entry to the portable venv executable.

    Non-destructively preserves the existing 'disabled' flag (default True when newly added)
    so the Console Web Search ON/OFF toggle remains the sole authority for enabling search.
    """
    base = data_dir if data_dir is not None else _hp.get_portable_cline_data_dir(portable_root)
    mcp_path = base / "settings" / "cline_mcp_settings.json"
    mcp_path.parent.mkdir(parents=True, exist_ok=True)
    doc: dict = {}
    if mcp_path.is_file():
        try:
            doc = json.loads(mcp_path.read_text(encoding="utf-8-sig"))
        except Exception:
            doc = {}
    servers = doc.setdefault("mcpServers", {})
    existing = servers.get("duckduckgo") if isinstance(servers.get("duckduckgo"), dict) else {}
    was_disabled = bool(existing.get("disabled", True))

    exe = ddg_mcp_exe(portable_root)
    if exe.is_file():
        cmd = str(exe)
        args: list[str] = []
    else:
        cmd = str(ddg_venv_python(portable_root))
        args = ["-m", "duckduckgo_mcp_server.server"]

    servers["duckduckgo"] = {
        "command": cmd,
        "args": args,
        "disabled": was_disabled,
        "autoApprove": list(existing.get("autoApprove") or ["search", "fetch_content"]),
    }
    mcp_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return mcp_path


def _find_python_for_venv(portable_root: Path | None = None) -> str:
    py = _hp.find_portable_python(portable_root, require_venv=True)
    if py:
        return py
    raise RuntimeError(
        "Python with 'venv' support is required to set up Portable DuckDuckGo MCP. "
        "Install portable 'Thonny' on the Software tab first."
    )


class _CurledPyPIRelay:
    """Loopback-only (127.0.0.1) PEP 503 PyPI HTTP relay backed by Windows Schannel curl.exe.

    Allows `pip install` inside a portable venv to fetch packages from PyPI reliably on
    antivirus-protected Windows machines where direct Python TLS hits WinError 10054.
    Strictly restricted to pypi.org/simple/ and files.pythonhosted.org/.
    """

    def __init__(self) -> None:
        self._srv: http.server.ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = 0

    def __enter__(self) -> "_CurledPyPIRelay":
        relay = self

        def _fetch_relay_bytes(upstream: str, headers: dict | None = None, timeout: float = 30.0) -> bytes:
            try:
                return si._curl_get_bytes(upstream, headers=headers, timeout=timeout)
            except Exception:
                req = urllib.request.Request(upstream, headers=headers or {"User-Agent": si._BROWSER_UA})
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    return resp.read()

        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                path = (self.path or "").split("?", 1)[0]
                try:
                    if path.startswith("/simple/"):
                        upstream = "https://pypi.org" + path
                        body = _fetch_relay_bytes(upstream, headers={"Accept": "text/html"}, timeout=30.0)
                        rewritten = body.replace(
                            b"https://files.pythonhosted.org/",
                            f"http://127.0.0.1:{relay.port}/files/".encode("ascii"),
                        )
                        self.send_response(200)
                        self.send_header("Content-Type", "text/html; charset=utf-8")
                        self.send_header("Content-Length", str(len(rewritten)))
                        self.send_header("Connection", "close")
                        self.end_headers()
                        self.wfile.write(rewritten)
                        self.wfile.flush()
                    elif path.startswith("/files/"):
                        upstream = "https://files.pythonhosted.org/" + path[len("/files/"):]
                        body = _fetch_relay_bytes(upstream, timeout=180.0)
                        self.send_response(200)
                        self.send_header("Content-Type", "application/octet-stream")
                        self.send_header("Content-Length", str(len(body)))
                        self.send_header("Connection", "close")
                        self.end_headers()
                        self.wfile.write(body)
                        self.wfile.flush()
                    else:
                        self.send_error(404)
                except OSError:
                    return
                except Exception as ex:
                    try:
                        msg = f"Relay fetch failed: {ex}".encode("utf-8", errors="replace")
                        self.send_response(502)
                        self.send_header("Content-Type", "text/plain; charset=utf-8")
                        self.send_header("Content-Length", str(len(msg)))
                        self.send_header("Connection", "close")
                        self.end_headers()
                        self.wfile.write(msg)
                    except OSError:
                        return

            def log_message(self, *_args) -> None:
                return

        self._srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = int(self._srv.server_address[1])
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc) -> None:
        if self._srv is not None:
            try:
                self._srv.shutdown()
                self._srv.server_close()
            except Exception:
                pass
            self._srv = None


def _pip_install_via_av_safe_transport(vpy: str, package: str, timeout: int = 240) -> subprocess.CompletedProcess:
    """Run pip install via loopback curl PyPI relay on Windows, with direct pip fallback."""
    if IS_WINDOWS and si._find_system_curl():
        with _CurledPyPIRelay() as relay:
            res = subprocess.run(
                [
                    vpy, "-m", "pip", "install", "--upgrade", "--quiet", "--disable-pip-version-check",
                    "--timeout", "60",
                    "--index-url", f"http://127.0.0.1:{relay.port}/simple",
                    "--trusted-host", "127.0.0.1",
                    package,
                ],
                stdin=subprocess.DEVNULL,
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=timeout, creationflags=_NO_WIN,
            )
            if res.returncode == 0:
                return res
    return subprocess.run(
        [vpy, "-m", "pip", "install", "--upgrade", "--quiet", "--disable-pip-version-check", "--timeout", "60", package],
        stdin=subprocess.DEVNULL,
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, creationflags=_NO_WIN,
    )



def install_portable_llm_bundle(
    portable_root: Path,
    log: Callable[[str], None],
    backend: str = "auto",
    data_dir: Path | None = None,
) -> dict:
    """Install portable llama-server + isolated DuckDuckGo MCP venv under <Target>\\PortableLLM\\."""
    root = Path(portable_root)
    hw = detect_host_hardware(root)
    eff_backend = hw["recommended_backend"] if backend == "auto" else backend
    if not IS_WINDOWS:
        eff_backend = "cpu"

    gpu_txt = ", ".join(f"{g['name']} ({g['vram_total_gb']} GB)" for g in (hw.get("gpus") or [])) or f"{hw['gpu_name']} ({hw['vram_total_gb']} GB)"
    log(f"  [*] Host hardware: {hw['ram_total_gb']} GB RAM | GPUs: {gpu_txt} -> backend={eff_backend}")
    tag, asset_name, url = resolve_llama_release_asset(backend=eff_backend, arch=hw["arch"])
    log(f"  [*] Downloading llama.cpp {tag} ({asset_name})...")

    pkg_dir = portable_llm_dir(root)
    pkg_dir.mkdir(parents=True, exist_ok=True)
    models_dir(root).mkdir(parents=True, exist_ok=True)
    archive = pkg_dir / asset_name

    last_pct = [-1]

    def _prog(done: int, total: int) -> None:
        if total > 0:
            pct = int(done * 100 / total)
            if pct >= last_pct[0] + 20 or pct == 100:
                last_pct[0] = pct
                log(f"      ... {pct}% ({done / 1048576:.1f} / {total / 1048576:.1f} MB)")

    _download_file(url, archive, progress_cb=_prog)
    stop_portable_llm(root)

    dest_llama = llama_dir(root)
    if dest_llama.exists():
        shutil.rmtree(dest_llama, ignore_errors=True)
    dest_llama.mkdir(parents=True, exist_ok=True)
    if str(archive).lower().endswith((".tar.gz", ".tgz")):
        import tarfile
        with tarfile.open(archive, "r:gz") as tf:
            tf.extractall(dest_llama)
    else:
        with zipfile.ZipFile(archive, "r") as zf:
            zf.extractall(dest_llama)
    try:
        archive.unlink()
    except OSError:
        pass

    exe = llama_server_exe(root)
    if not exe.is_file():
        target_name = "llama-server.exe" if IS_WINDOWS else "llama-server"
        found_bin = next((p for p in dest_llama.rglob(target_name) if p.is_file()), None)
        if found_bin is not None:
            for item in list(found_bin.parent.iterdir()):
                dst_item = dest_llama / item.name
                if not dst_item.exists():
                    shutil.move(str(item), str(dst_item))
            exe = llama_server_exe(root)
    if not exe.is_file():
        raise RuntimeError(f"llama-server binary not found after extracting {asset_name}.")
    if not IS_WINDOWS:
        try:
            os.chmod(exe, 0o755)
        except OSError:
            pass
    log(f"  [PASS] Extracted portable llama-server ({tag}) -> {exe}")

    venv = ddg_venv_dir(root)
    ddg_ok = False
    try:
        py_host = _find_python_for_venv(root)
        if not ddg_venv_python(root).is_file():
            log(f"  [*] Creating portable Python venv for DuckDuckGo MCP -> {venv}")
            res = subprocess.run(
                [py_host, "-m", "venv", str(venv)],
                stdin=subprocess.DEVNULL,
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=120, creationflags=_NO_WIN,
            )
            if res.returncode != 0:
                raise RuntimeError((res.stderr or res.stdout or "venv creation failed").strip()[:220])
        vpy = str(ddg_venv_python(root))
        log("  [*] Installing duckduckgo-mcp-server into portable venv...")
        res2 = _pip_install_via_av_safe_transport(vpy, "duckduckgo-mcp-server", timeout=240)
        if res2.returncode != 0:
            raise RuntimeError((res2.stderr or res2.stdout or "pip install failed").strip()[:240])
        mcp_file = register_portable_ddg_mcp(root, data_dir=data_dir)
        ddg_ok = True
        log(f"  [PASS] Portable DuckDuckGo MCP ready and wired in {mcp_file}")
    except Exception as ex:
        log(f"  [WARN] Portable DuckDuckGo MCP setup warning: {ex}")

    man = save_manifest(root, {"llama_tag": tag, "backend": eff_backend, "ddg_installed": ddg_ok})
    log(f"  [PASS] Portable LLM bundle installed ({man.name}). Click 'Models' to pull a GGUF model.")
    return load_manifest(root)


_SHARD_RE = re.compile(r"-(\d{5})-of-(\d{5})$", re.I)


def _strip_shard_suffix(stem: str) -> str:
    return _SHARD_RE.sub("", stem)


def list_downloaded_models(portable_root: Path) -> list[dict]:
    """List local .gguf files inside <Target>\\LocalLLM\\models\\ (including nested & sharded GGUFs)."""
    mdir = models_dir(portable_root)
    if not mdir.is_dir():
        return []
    by_fname = {m["filename"].lower(): m for m in MODEL_CATALOG}
    out: list[dict] = []
    for p in sorted(mdir.rglob("*.gguf"), key=lambda x: str(x.relative_to(mdir)).lower()):
        if "mmproj" in p.name.lower():
            continue
        m_sh = _SHARD_RE.search(p.stem)
        if m_sh and int(m_sh.group(1)) > 1:
            continue
        rel_name = str(p.relative_to(mdir)).replace("\\", "/")
        clean_stem = _strip_shard_suffix(p.stem)
        meta = by_fname.get(p.name.lower(), {})
        total_bytes = p.stat().st_size
        if m_sh:
            pref = clean_stem.lower() + "-"
            total_bytes = sum(
                sib.stat().st_size
                for sib in p.parent.glob("*.gguf")
                if sib.name.lower().startswith(pref)
            )
        out.append({
            "filename": rel_name,
            "path": str(p),
            "size_gb": round(total_bytes / (1024 ** 3), 2),
            "alias": meta.get("alias") or clean_stem,
            "name": meta.get("name") or clean_stem,
            "ctx_default": int(meta.get("ctx_default") or DEFAULT_CTX_SIZE),
        })
    return out


def download_gguf_model(
    model_entry: dict,
    portable_root: Path,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Stream a single-file or multi-shard GGUF model from Hugging Face into <Target>\\LocalLLM\\models\\."""
    mdir = models_dir(portable_root)
    mdir.mkdir(parents=True, exist_ok=True)
    shards = model_entry.get("shard_files")
    if isinstance(shards, list) and len(shards) > 1:
        total_all = sum(max(0, int(s.get("size_bytes") or 0)) for s in shards)
        done_prev = 0
        first_dest: Path | None = None
        for sh in shards:
            rel_fn = str(sh.get("filename") or "").strip()
            sh_url = str(sh.get("url") or "").strip()
            sh_sz = max(0, int(sh.get("size_bytes") or 0))
            dest_s = mdir / rel_fn
            dest_s.parent.mkdir(parents=True, exist_ok=True)
            if first_dest is None:
                first_dest = dest_s

            def _sh_prog(d_cur: int, t_cur: int, base=done_prev, tot=total_all) -> None:
                if progress_cb:
                    progress_cb(base + d_cur, tot if tot > 0 else (base + t_cur))

            _download_file(sh_url, dest_s, progress_cb=_sh_prog, cancel_event=cancel_event, timeout=45)
            done_prev += dest_s.stat().st_size if dest_s.is_file() else sh_sz
        dest = first_dest or (mdir / str(model_entry["filename"]))
    else:
        dest = mdir / str(model_entry["filename"])
        dest.parent.mkdir(parents=True, exist_ok=True)
        _download_file(str(model_entry["url"]), dest, progress_cb=progress_cb, cancel_event=cancel_event, timeout=45)
    rel_active = str(dest.relative_to(mdir)).replace("\\", "/") if dest.is_relative_to(mdir) else dest.name
    man = load_manifest(portable_root)
    if not man.get("active_model"):
        save_manifest(portable_root, {
            "active_model": rel_active,
            "active_alias": model_entry.get("alias") or _strip_shard_suffix(dest.stem),
            "ctx_size": int(model_entry.get("ctx_default") or DEFAULT_CTX_SIZE),
        })
    return dest


def import_local_gguf_model(src_gguf: str | Path, portable_root: Path) -> Path:
    """Copy a user-selected local .gguf (plus sibling shards if sharded) into <Target>\\LocalLLM\\models\\."""
    src = Path(src_gguf).resolve()
    if not src.is_file() or src.suffix.lower() != ".gguf":
        raise FileNotFoundError(f"Selected file is not a valid .gguf model: {src}")
    mdir = models_dir(portable_root).resolve()
    mdir.mkdir(parents=True, exist_ok=True)
    if src.is_relative_to(mdir):
        return src
    m_sh = _SHARD_RE.search(src.stem)
    if m_sh:
        base_stem = _strip_shard_suffix(src.stem)
        sub = mdir / re.sub(r"[^A-Za-z0-9._-]+", "_", base_stem).strip("_")
        sub.mkdir(parents=True, exist_ok=True)
        pref = base_stem.lower() + "-"
        first_dst: Path | None = None
        for sib in sorted(src.parent.glob("*.gguf"), key=lambda x: x.name.lower()):
            if sib.name.lower().startswith(pref):
                d = sub / sib.name
                if not d.exists() or d.stat().st_size != sib.stat().st_size:
                    shutil.copy2(sib, d)
                if first_dst is None or "-00001-of-" in sib.name.lower():
                    first_dst = d
        return first_dst or (sub / src.name)
    dst = mdir / src.name
    if not dst.exists() or dst.stat().st_size != src.stat().st_size:
        shutil.copy2(src, dst)
    return dst


def set_active_model(portable_root: Path, filename: str, alias: str = "", ctx_size: int | None = None) -> dict:
    p = models_dir(portable_root) / filename
    if not p.is_file():
        raise FileNotFoundError(f"Model file not found: {p}")
    updates: dict = {"active_model": p.name, "active_alias": alias or p.stem}
    if ctx_size:
        updates["ctx_size"] = int(ctx_size)
    save_manifest(portable_root, updates)
    return load_manifest(portable_root)


def delete_downloaded_model(portable_root: Path, filename: str) -> None:
    p = models_dir(portable_root) / filename
    man = load_manifest(portable_root)
    if man.get("active_model") == filename and is_portable_llm_running(portable_root):
        stop_portable_llm(portable_root)
    if p.is_file():
        p.unlink()
    if man.get("active_model") == filename:
        rem = list_downloaded_models(portable_root)
        save_manifest(portable_root, {
            "active_model": rem[0]["filename"] if rem else "",
            "active_alias": rem[0]["alias"] if rem else "",
        })


def _read_pid(portable_root: Path) -> int:
    pf = pid_file_path(portable_root)
    if pf.is_file():
        try:
            return int(pf.read_text(encoding="utf-8").strip())
        except Exception:
            pass
    return 0


def is_portable_llm_running(portable_root: Path, port: int | None = None) -> bool:
    man = load_manifest(portable_root)
    eff_port = int(port or man.get("port") or DEFAULT_PORT)
    return _test_tcp("127.0.0.1", eff_port, timeout=0.45)


def is_portable_llm_ready(portable_root: Path, port: int | None = None, timeout: float = 1.5) -> bool:
    """Return True when llama-server is listening AND responds HTTP 200 on /health or /v1/models."""
    man = load_manifest(portable_root)
    eff_port = int(port or man.get("port") or DEFAULT_PORT)
    if not _test_tcp("127.0.0.1", eff_port, timeout=0.45):
        return False
    for path in ("/health", "/v1/models"):
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{eff_port}{path}", headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if int(getattr(resp, "status", 200)) == 200:
                    return True
        except Exception:
            continue
    return False


def _win32_find_pids_by_exe(exe_path: Path) -> list[int]:
    """Return running PIDs whose full executable image path matches exe_path (pure Win32 ctypes)."""
    if not IS_WINDOWS:
        return []
    try:
        target_full = os.path.normcase(os.path.normpath(str(exe_path.resolve())))
        target_name = os.path.normcase(exe_path.name)
    except Exception:
        return []
    if not target_name:
        return []
    # Use a dedicated kernel32 handle so argtypes never pollute the process-global ctypes.windll.kernel32 singleton.
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_uint32), ("cntUsage", ctypes.c_uint32),
            ("th32ProcessID", ctypes.c_uint32), ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", ctypes.c_uint32), ("cntThreads", ctypes.c_uint32),
            ("th32ParentProcessID", ctypes.c_uint32), ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", ctypes.c_uint32), ("szExeFile", ctypes.c_wchar * 260),
        ]

    k32.CreateToolhelp32Snapshot.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    k32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W)]
    k32.Process32FirstW.restype = ctypes.c_int
    k32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W)]
    k32.Process32NextW.restype = ctypes.c_int
    k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint32)]
    k32.QueryFullProcessImageNameW.restype = ctypes.c_int
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.CloseHandle.restype = ctypes.c_int

    snap = k32.CreateToolhelp32Snapshot(0x00000002, 0)
    if not snap or snap == INVALID_HANDLE_VALUE:
        return []
    hits: list[int] = []
    try:
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = k32.Process32FirstW(snap, ctypes.byref(pe))
        while ok:
            if os.path.normcase(pe.szExeFile) == target_name:
                pid = int(pe.th32ProcessID)
                h = k32.OpenProcess(0x1000, 0, pid)
                if h:
                    try:
                        buf = ctypes.create_unicode_buffer(1024)
                        size = ctypes.c_uint32(len(buf))
                        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                            if os.path.normcase(os.path.normpath(buf.value)) == target_full:
                                hits.append(pid)
                    finally:
                        k32.CloseHandle(h)
            ok = k32.Process32NextW(snap, ctypes.byref(pe))
    except Exception:
        pass
    finally:
        k32.CloseHandle(snap)
    return sorted(set(hits))


def _win32_terminate_pid(pid: int, wait_ms: int = 3000) -> bool:
    """Force-terminate a Windows process directly via Win32 TerminateProcess (zero subprocess dependency)."""
    if not IS_WINDOWS or int(pid or 0) <= 0:
        return False
    if not _hp._is_pid_alive(int(pid)):
        return True
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    k32.TerminateProcess.restype = ctypes.c_int
    k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    k32.WaitForSingleObject.restype = ctypes.c_uint32
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.CloseHandle.restype = ctypes.c_int
    h = k32.OpenProcess(0x0001 | 0x00100000, 0, int(pid))
    if not h:
        return not _hp._is_pid_alive(int(pid))
    try:
        k32.TerminateProcess(h, 1)
        k32.WaitForSingleObject(h, int(wait_ms))
    finally:
        k32.CloseHandle(h)
    return not _hp._is_pid_alive(int(pid))


def is_portable_llm_process_alive(portable_root: Path) -> bool:
    """Return True if the PID stored in LocalLLM\\server.pid is still alive."""
    pid = _read_pid(Path(portable_root))
    return bool(pid > 0 and _hp._is_pid_alive(pid))


def find_managed_llama_pids(portable_root: Path, port: int | None = None) -> list[int]:
    """Find running PIDs belonging to this workspace's managed LocalLLM (llama-server.exe)."""
    root = Path(portable_root)
    pids: set[int] = set()
    pid = _read_pid(root)
    if pid > 0 and _hp._is_pid_alive(pid):
        pids.add(pid)
    if IS_WINDOWS:
        exe_pids = _win32_find_pids_by_exe(llama_server_exe(root))
        if exe_pids:
            if port is None or _test_tcp("127.0.0.1", int(port), timeout=0.35):
                pids.update(exe_pids)
            else:
                try:
                    man_port = int(load_manifest(root).get("port") or 0)
                except Exception:
                    man_port = 0
                if man_port and man_port == int(port):
                    pids.update(exe_pids)
    else:
        try:
            res = subprocess.run(
                ["pgrep", "-f", str(llama_server_exe(root))],
                capture_output=True, text=True, timeout=2.0,
            )
            for ln in (res.stdout or "").splitlines():
                if ln.strip().isdigit():
                    pids.add(int(ln.strip()))
        except Exception:
            pass
    return sorted(pids)


def is_managed_portable_llm_running(portable_root: Path, port: int | None = None) -> bool:
    """Return True when this workspace's managed LocalLLM llama-server process is currently running."""
    return bool(find_managed_llama_pids(portable_root, port=port))


_LLAMA_FLAGS_CACHE: dict[str, set[str]] = {}
LOCAL_CTX_TIERS: tuple[int, ...] = (16384, 32768, 65536, 98304, 131072, 196608, 262144)


def _detect_llama_server_flags(exe: Path) -> set[str]:
    """Detect supported memory-optimization flags from `llama-server --help` (cached per binary path)."""
    key = str(exe)
    if key in _LLAMA_FLAGS_CACHE:
        return _LLAMA_FLAGS_CACHE[key]
    supported: set[str] = set()
    ok_probe = False
    try:
        sub_env = _hp.clean_subprocess_env()
        with _hp.isolated_child_dll_dir():
            res = subprocess.run(
                [str(exe), "--help"],
                cwd=str(exe.parent),
                env=sub_env,
                stdin=subprocess.DEVNULL,
                capture_output=True, text=True, encoding="utf-8", errors="ignore",
                timeout=15, creationflags=_NO_WIN,
            )
        txt = (res.stdout or "") + "\n" + (res.stderr or "")
        ok_probe = (res.returncode == 0 and len(txt) > 200)
        for flag in ("--flash-attn", "--cache-type-k", "--cache-type-v", "--fit", "--no-reasoning-preserve", "--models-preset", "--load-mode", "--no-mmap"):
            if flag in txt:
                supported.add(flag)
    except Exception:
        pass
    if supported or ok_probe:
        _LLAMA_FLAGS_CACHE[key] = supported
    return supported


def compute_local_ctx_limits(
    hw: dict | None,
    model_size_gb: float = 0.0,
    n_ctx_train: int = 0,
) -> tuple[int, int]:
    """Compute safe (initial_ctx, max_safe_ctx) for managed LocalLLM, keeping startup lean on low-end & hybrid hardware."""
    h = hw or {}
    ram_tot = float(h.get("ram_total_gb") or 16.0)
    vram_tot = float(h.get("vram_total_gb") or h.get("vram_gb") or 0.0)
    msz = max(float(model_size_gb or 0.0), 2.5)
    vram_headroom = (vram_tot - msz) if vram_tot >= 3.5 else -1.0
    total_headroom = (ram_tot + vram_tot) - max(msz, 4.0)
    if vram_headroom >= 8.0:
        # Pure GPU fit with generous VRAM headroom -> fast prefill even at 65k
        init_c, max_c = 65536, 131072
    elif vram_headroom >= 2.5:
        # Pure GPU fit on mid-range VRAM -> stay 100% in VRAM at 32k, expand up to 65k if needed
        init_c, max_c = 32768, 65536
    elif total_headroom >= 32.0:
        # Hybrid CPU+GPU offload with ample RAM -> start lean at 32k for fast prefill, expand up to 131k on demand
        init_c, max_c = 32768, 131072
    elif total_headroom >= 16.0:
        # Hybrid CPU+GPU offload -> start lean at 32k so more layers stay in VRAM and cold prefill is faster
        init_c, max_c = 32768, 98304
    elif total_headroom >= 8.0:
        init_c, max_c = 24576, 49152
    else:
        # Low-end 4-8 GB laptops -> keep initial KV cache compact (16k)
        init_c, max_c = 16384, 32768
    if int(n_ctx_train or 0) > 0:
        cap = max(8192, int(n_ctx_train))
        init_c = min(init_c, cap)
        max_c = min(max_c, cap)
    return int(init_c), int(max(init_c, max_c))


def resolve_effective_load_mode(
    hw: dict | None,
    model_size_gb: float = 0.0,
    user_load_mode: str = "auto",
) -> str:
    """Return 'none' (no-mmap) for hybrid CPU+GPU offload or explicit user override, else 'mmap'."""
    mode = (user_load_mode or "auto").strip().lower()
    if mode in ("none", "no-mmap"):
        return "none"
    if mode == "mmap":
        return "mmap"
    h = hw or {}
    vram_free = float(h.get("vram_free_gb") or h.get("vram_total_gb") or h.get("vram_gb") or 0.0)
    # Only use --load-mode none / --no-mmap when a GPU is present AND the model spills over VRAM onto CPU RAM
    if vram_free >= 2.0 and float(model_size_gb or 0.0) > (vram_free * 0.85):
        return "none"
    return "mmap"


def _parse_ctx_from_args(args: list) -> int:
    for i, tok in enumerate(args or []):
        s = str(tok or "").strip()
        if s in ("--ctx-size", "-c") and i + 1 < len(args):
            try:
                return int(str(args[i + 1]).strip())
            except ValueError:
                pass
        if s.startswith("--ctx-size="):
            try:
                return int(s.split("=", 1)[1].strip())
            except ValueError:
                pass
    return 0


def get_running_model_ctx_meta(port: int, model_id: str = "", timeout: float = 1.5) -> tuple[int, int]:
    """Query running local llama-server for (live_n_ctx, n_ctx_train) across single-model and router-preset modes."""
    live_ctx, train_ctx = 0, 0
    want = (model_id or "").strip().lower()
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{int(port)}/v1/models", headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            doc = json.loads(resp.read().decode("utf-8", errors="replace"))
        items = [x for x in (doc.get("data") or []) if isinstance(x, dict)]
        if want:
            items.sort(key=lambda x: 0 if str(x.get("id") or "").strip().lower() == want else 1)
        for item in items:
            meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}
            if meta:
                live_ctx = int(meta.get("n_ctx") or live_ctx or 0)
                train_ctx = int(meta.get("n_ctx_train") or train_ctx or 0)
            if live_ctx <= 0 and isinstance(item.get("status"), dict):
                live_ctx = _parse_ctx_from_args(item["status"].get("args") or []) or live_ctx
            if train_ctx <= 0 and item.get("context_length"):
                train_ctx = int(item.get("context_length") or 0)
            if live_ctx > 0:
                break
    except Exception:
        pass
    if live_ctx <= 0:
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{int(port)}/props", headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                doc = json.loads(resp.read().decode("utf-8", errors="replace"))
            live_ctx = int(((doc.get("default_generation_settings") or {}).get("n_ctx")) or 0)
        except Exception:
            pass
    return live_ctx, train_ctx


def write_models_preset_ini(
    portable_root: Path,
    *,
    active_alias: str = "",
    ctx_size: int = DEFAULT_CTX_SIZE,
    sup_flags: set[str] | None = None,
    gpu_device: str = "",
    gpus: list[dict] | None = None,
    load_mode: str = "mmap",
) -> tuple[Path, list[dict]]:
    """Generate LocalLLM\\models_preset.ini exposing ALL local GGUFs (including nested subfolders & shards) on /v1/models."""
    root = Path(portable_root)
    local_models = list_downloaded_models(root)
    sup = sup_flags or set()
    dev_args = build_llama_device_args(gpu_device, gpus)

    lines = [
        "version = 1",
        "",
        "[*]",
        f"ctx-size = {int(ctx_size or DEFAULT_CTX_SIZE)}",
        "parallel = 1",
        "jinja = true",
    ]
    if "--flash-attn" in sup:
        lines.append("flash-attn = on")
    if "--cache-type-k" in sup and "--cache-type-v" in sup:
        lines.append("cache-type-k = q8_0")
        lines.append("cache-type-v = q8_0")
    if "--fit" in sup:
        lines.append("fit = on")
    if "--no-reasoning-preserve" in sup:
        lines.append("no-reasoning-preserve = true")
    if (load_mode or "").strip().lower() == "none":
        if "--load-mode" in sup:
            lines.append("load-mode = none")
        elif "--no-mmap" in sup:
            lines.append("no-mmap = true")

    i = 0
    while i < len(dev_args):
        flag = dev_args[i]
        val = dev_args[i + 1] if (i + 1 < len(dev_args)) else ""
        if flag == "--device" and val:
            lines.append(f"device = {val}")
            i += 2
        elif flag == "--split-mode" and val:
            lines.append(f"split-mode = {val}")
            i += 2
        elif flag in ("-ngl", "--n-gpu-layers") and val:
            lines.append(f"n-gpu-layers = {val}")
            i += 2
        else:
            i += 1

    # Put active model first so default ordering matches the configured active model
    want = (active_alias or "").strip().lower()
    ordered = sorted(
        local_models,
        key=lambda m: (0 if str(m.get("alias") or "").strip().lower() == want else 1, str(m.get("filename") or "").lower()),
    )
    used_sections: set[str] = set()
    valid_ordered: list[dict] = []
    for m in ordered:
        mp = Path(str(m.get("path") or ""))
        if mp.is_file() and mp.stat().st_size >= 8:
            try:
                with open(mp, "rb") as _fh:
                    _hdr = _fh.read(8)
                if _hdr[:4] == b"GGUF":
                    _ver = int.from_bytes(_hdr[4:8], "little", signed=False)
                    if not (1 <= _ver <= 3):
                        continue
            except OSError:
                continue
        sec = re.sub(r"[\r\n\[\]]+", "_", str(m.get("alias") or Path(str(m.get("filename") or "model")).stem)).strip() or "model"
        base_sec = sec
        n = 2
        while sec.lower() in used_sections:
            sec = f"{base_sec}-{n}"
            n += 1
        used_sections.add(sec.lower())
        lines.extend(["", f"[{sec}]", f"model = {m['path']}"])
        valid_ordered.append(m)

    p = models_preset_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p, valid_ordered


def _is_valid_gguf_header(path: str | Path) -> bool:
    """Return True if path starts with valid GGUF magic and supported header version (1..3)."""
    try:
        p = Path(path)
        if not p.is_file() or p.stat().st_size < 32:
            return False
        with open(p, "rb") as fh:
            hdr = fh.read(8)
        if len(hdr) < 8 or hdr[:4] != b"GGUF":
            return False
        ver = int.from_bytes(hdr[4:8], "little", signed=False)
        return 1 <= ver <= 3
    except OSError:
        return False


def get_last_llama_load_error(portable_root: Path | None = None) -> str:
    """Return the most recent concise model-loading error from LocalLLM\\llama-server.log (or '')."""
    root = Path(portable_root) if portable_root else _IDE_ROOT
    lp = server_log_path(root)
    if not lp.is_file():
        return ""
    try:
        tail = lp.read_text(encoding="utf-8", errors="ignore")[-8192:]
    except OSError:
        return ""
    best = ""
    for line in reversed(tail.splitlines()):
        s = line.strip()
        if not s:
            continue
        low = s.lower()
        if any(k in low for k in (
            "unknown pre-tokenizer", "unknown model architecture", "error loading model",
            "out of memory", "failed to allocate", "not enough memory",
        )):
            best = re.sub(r"^\[\d+\]\s*[\d.]+\s*[EIW]\s*", "", s).strip()[:240]
            if "unknown pre-tokenizer" in low or "unknown model architecture" in low:
                best += " (update LocalLLM llama-server to a newer build)"
            break
    return best


def unload_loaded_llama_models(
    port: int,
    *,
    exclude_model: str = "",
    wait_sec: float = 12.0,
) -> list[str]:
    """Unload all currently loaded/loading models on a localhost llama-server router and wait until freed."""
    origin = f"http://127.0.0.1:{int(port)}"
    excl = (exclude_model or "").strip().lower()

    def _list_states() -> dict[str, str]:
        try:
            req = urllib.request.Request(f"{origin}/v1/models", headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                doc = json.loads(resp.read().decode("utf-8", errors="replace"))
            out: dict[str, str] = {}
            for item in (doc.get("data") or []):
                if isinstance(item, dict) and item.get("id"):
                    st = (item.get("status") or {}).get("value") if isinstance(item.get("status"), dict) else ""
                    out[str(item["id"])] = str(st or "").strip().lower()
            return out
        except Exception:
            return {}

    states = _list_states()
    to_unload = [
        mid for mid, st in states.items()
        if st in ("loaded", "loading") and (not excl or mid.lower() != excl)
    ]
    unloaded: list[str] = []
    for mid in to_unload:
        try:
            req = urllib.request.Request(
                f"{origin}/models/unload",
                data=json.dumps({"model": mid}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=8.0) as resp:
                if 200 <= int(getattr(resp, "status", 200)) < 300:
                    unloaded.append(mid)
        except Exception:
            continue
    if unloaded:
        dl = time.time() + max(0.5, float(wait_sec))
        while time.time() < dl:
            cur = _list_states()
            if all(cur.get(mid, "unloaded") not in ("loaded", "loading") for mid in unloaded):
                break
            time.sleep(0.25)
    return unloaded


def load_llama_model(
    port: int,
    model_id: str,
    *,
    portable_root: Path | None = None,
    wait_sec: float = 240.0,
) -> tuple[bool, str]:
    """Explicitly load a model on a localhost llama-server router and wait until loaded (or return exact log error)."""
    mid = (model_id or "").strip()
    if not mid:
        return False, "Model ID is blank."
    origin = f"http://127.0.0.1:{int(port)}"
    try:
        req = urllib.request.Request(
            f"{origin}/models/load",
            data=json.dumps({"model": mid}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            if not (200 <= int(getattr(resp, "status", 200)) < 300):
                return False, f"HTTP {resp.status} loading '{mid}'."
    except Exception as ex:
        hint = get_last_llama_load_error(portable_root)
        return False, f"Failed to load '{mid}': {hint or ex}"

    dl = time.time() + max(2.0, float(wait_sec))
    saw_loading = False
    while time.time() < dl:
        try:
            req_s = urllib.request.Request(f"{origin}/v1/models", headers={"Accept": "application/json"})
            with urllib.request.urlopen(req_s, timeout=2.5) as resp:
                doc = json.loads(resp.read().decode("utf-8", errors="replace"))
            st_val = ""
            for item in (doc.get("data") or []):
                if isinstance(item, dict) and str(item.get("id") or "").strip().lower() == mid.lower():
                    st_val = str(((item.get("status") or {}).get("value")) or "").strip().lower()
                    break
            if st_val == "loaded":
                return True, f"Loaded '{mid}' on LocalLLM :{port}."
            if st_val == "loading":
                saw_loading = True
            elif saw_loading and st_val in ("unloaded", "failed", "error"):
                hint = get_last_llama_load_error(portable_root)
                return False, f"Model '{mid}' failed to load: {hint or st_val}"
        except Exception:
            pass
        time.sleep(0.5)
    hint = get_last_llama_load_error(portable_root)
    return False, f"Timed out loading '{mid}': {hint or 'still loading'}"


def start_portable_llm(
    portable_root: Path,
    model_filename: str | None = None,
    port: int | None = None,
    ctx_size: int | None = None,
    gpu_device: str | None = None,
    on_spawned: Callable[[], None] | None = None,
) -> str:
    """Start portable llama-server silently bound to 127.0.0.1 with --jinja tool-calling and selected GPU."""
    root = Path(portable_root)
    exe = llama_server_exe(root)
    if not exe.is_file():
        raise RuntimeError("Portable llama-server is not installed yet. Check it and click Install / Update.")

    man = load_manifest(root)
    eff_port = int(port or man.get("port") or DEFAULT_PORT)
    fname = (model_filename or man.get("active_model") or "").strip()
    if not fname:
        local = list_downloaded_models(root)
        if not local:
            raise RuntimeError("No GGUF model downloaded yet. Click 'Models' on the Software tab to pull a model.")
        fname = local[0]["filename"]
        alias = local[0]["alias"]
    else:
        by_fname = {m["filename"].lower(): m for m in MODEL_CATALOG}
        meta = by_fname.get(Path(fname).name.lower(), {})
        clean_stem = _strip_shard_suffix(Path(fname).stem)
        alias = meta.get("alias") or clean_stem
        if Path(fname).name.lower() == Path(str(man.get("active_model") or "")).name.lower() and man.get("active_alias"):
            alias = str(man.get("active_alias"))

    mpath = models_dir(root) / Path(fname)
    if not mpath.is_file():
        # Search nested subfolders if fname was stored as a basename
        hits = [m for m in list_downloaded_models(root) if Path(m["filename"]).name.lower() == Path(fname).name.lower() or m["alias"].lower() == Path(fname).stem.lower()]
        if hits:
            fname = hits[0]["filename"]
            alias = hits[0]["alias"]
            mpath = Path(hits[0]["path"])
    if not mpath.is_file():
        raise RuntimeError(f"Active model file missing: {mpath.name}. Open 'Models' to select or pull a model.")

    if _test_tcp("127.0.0.1", eff_port, timeout=0.5):
        return f"Portable llama-server already running on 127.0.0.1:{eff_port} ({alias})."

    hw = detect_host_hardware(root)
    model_gb = round(_measure_model_total_bytes(mpath) / (1024 ** 3), 2) if mpath.is_file() else 0.0
    hw_init_ctx, _hw_max_ctx = compute_local_ctx_limits(hw, model_size_gb=model_gb)
    ctx_override = int(man.get("ctx_override") or 0)
    if ctx_size is not None and int(ctx_size) > 0:
        eff_ctx = int(ctx_size)
    elif ctx_override > 0:
        eff_ctx = ctx_override
    else:
        # Always boot at the hardware-optimal initial_ctx (respecting low-end 16k; auto-router expands on demand)
        eff_ctx = int(hw_init_ctx)

    gpus = hw.get("gpus") or detect_all_gpus(root)
    eff_gpu = (gpu_device if gpu_device is not None else str(man.get("gpu_device") or "")).strip()
    if not eff_gpu and gpus:
        best = pick_default_gpu(gpus) or gpus[0]
        eff_gpu = str(best.get("device_id") or "")
    dev_args = build_llama_device_args(eff_gpu, gpus)
    user_lm = str(man.get("load_mode") or "auto").strip().lower()
    eff_load_mode = resolve_effective_load_mode(hw, model_size_gb=model_gb, user_load_mode=user_lm)

    save_manifest(root, {
        "active_model": fname, "active_alias": alias, "port": eff_port,
        "ctx_size": eff_ctx, "gpu_device": eff_gpu,
    })

    sup_flags = _detect_llama_server_flags(exe)
    if "--models-preset" in sup_flags:
        preset_p, all_mdls = write_models_preset_ini(
            root,
            active_alias=alias,
            ctx_size=eff_ctx,
            sup_flags=sup_flags,
            gpu_device=eff_gpu,
            gpus=gpus,
            load_mode=eff_load_mode,
        )
        cmd = [
            str(exe),
            "--host", "127.0.0.1",
            "--port", str(eff_port),
            "--models-preset", str(preset_p),
            "--models-max", "1",
            "--models-autoload",
        ]
    else:
        opt_args: list[str] = []
        if "--flash-attn" in sup_flags:
            opt_args.extend(["-fa", "on"])
        if "--cache-type-k" in sup_flags and "--cache-type-v" in sup_flags:
            opt_args.extend(["-ctk", "q8_0", "-ctv", "q8_0"])
        if "--fit" in sup_flags:
            opt_args.extend(["--fit", "on"])
        if "--no-reasoning-preserve" in sup_flags:
            opt_args.append("--no-reasoning-preserve")
        if eff_load_mode == "none":
            if "--load-mode" in sup_flags:
                opt_args.extend(["--load-mode", "none"])
            elif "--no-mmap" in sup_flags:
                opt_args.append("--no-mmap")

        cmd = [
            str(exe),
            "--host", "127.0.0.1",
            "--port", str(eff_port),
            "-m", str(mpath),
            "--alias", str(alias),
            "--ctx-size", str(eff_ctx),
            "--parallel", "1",
            "--jinja",
        ] + opt_args + dev_args
    log_p = server_log_path(root)
    log_p.parent.mkdir(parents=True, exist_ok=True)
    log_fh = log_p.open("wb")
    try:
        try:
            import storage as _hp
            sub_env = _hp.clean_subprocess_env()
        except Exception:
            sub_env = os.environ.copy()
        with _hp.isolated_child_dll_dir():
            proc = subprocess.Popen(
                cmd,
                cwd=str(exe.parent),
                env=sub_env,
                stdin=subprocess.DEVNULL,
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                close_fds=True,
                creationflags=(_NO_WIN | _NEW_GROUP) if IS_WINDOWS else 0,
            )
    finally:
        log_fh.close()

    pid_file_path(root).write_text(str(proc.pid), encoding="utf-8")
    if on_spawned is not None:
        try:
            on_spawned()
        except Exception:
            pass

    deadline = time.time() + 4.0
    while time.time() < deadline:
        if proc.poll() is not None:
            tail = ""
            try:
                tail = log_p.read_text(encoding="utf-8", errors="ignore")[-260:].strip()
            except Exception:
                pass
            raise RuntimeError(f"llama-server exited early (code {proc.returncode}). {tail}")
        if _test_tcp("127.0.0.1", eff_port, timeout=0.35):
            break
        time.sleep(0.25)

    gpu_note = f" on {eff_gpu}" if eff_gpu else ""
    return f"Started Portable llama-server (PID {proc.pid}) on http://127.0.0.1:{eff_port}/v1 with '{alias}' (ctx={eff_ctx:,}){gpu_note}."


def stop_portable_llm(portable_root: Path, port: int | None = None) -> bool:
    """Terminate the managed LocalLLM llama-server process cleanly if running."""
    root = Path(portable_root)
    sub_env = _hp.clean_subprocess_env()
    target_pids: set[int] = set(find_managed_llama_pids(root, port=port))
    pid_from_file = _read_pid(root)
    if pid_from_file > 0:
        target_pids.add(pid_from_file)
    stopped = False
    for pid in sorted(target_pids):
        try:
            if IS_WINDOWS:
                with _hp.isolated_child_dll_dir():
                    res = subprocess.run(
                        ["taskkill", "/PID", str(pid), "/T", "/F"],
                        env=sub_env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=8, creationflags=_NO_WIN,
                    )
                if res.returncode == 0:
                    stopped = True
                if _hp._is_pid_alive(pid) and _win32_terminate_pid(pid):
                    stopped = True
            else:
                os.kill(pid, 15)
                stopped = True
        except Exception:
            if IS_WINDOWS and _win32_terminate_pid(pid):
                stopped = True
    if IS_WINDOWS and (not stopped or (port and _test_tcp("127.0.0.1", int(port), timeout=0.35))):
        exe_str = str(llama_server_exe(root).resolve()).lower()
        port_check = (
            f" -or ($_.CommandLine -and $_.CommandLine -match '--port\\s+{int(port)}\\b')"
            if port else ""
        )
        try:
            ps_cmd = (
                "Get-CimInstance Win32_Process -Filter \"Name='llama-server.exe'\" | "
                "ForEach-Object { if (($_.ExecutablePath -and $_.ExecutablePath.ToLower() -eq '"
                + exe_str.replace("'", "''")
                + "')" + port_check + ") { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; Write-Output $_.ProcessId } }"
            )
            with _hp.isolated_child_dll_dir():
                res2 = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-Command", ps_cmd],
                    env=sub_env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=8, creationflags=_NO_WIN,
                )
            for ln in (res2.stdout or "").splitlines():
                if ln.strip().isdigit():
                    stopped = True
                    _win32_terminate_pid(int(ln.strip()), wait_ms=1500)
        except Exception:
            pass
    if IS_WINDOWS and port and _test_tcp("127.0.0.1", int(port), timeout=0.35):
        # Fallback: find the exact process listening on 127.0.0.1:<port> and terminate it if it is llama-server
        try:
            ps_port = (
                f"$conns = Get-NetTCPConnection -LocalPort {int(port)} -State Listen -ErrorAction SilentlyContinue; "
                "foreach ($c in $conns) { "
                "$p = Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue; "
                "if ($p -and $p.ProcessName -like '*llama-server*') { "
                "Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue; Write-Output $p.Id } }"
            )
            with _hp.isolated_child_dll_dir():
                res3 = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-Command", ps_port],
                    env=sub_env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=8, creationflags=_NO_WIN,
                )
            for ln in (res3.stdout or "").splitlines():
                if ln.strip().isdigit():
                    stopped = True
                    _win32_terminate_pid(int(ln.strip()), wait_ms=1500)
        except Exception:
            pass
    pf = pid_file_path(root)
    if port:
        dl = time.time() + 4.0
        while time.time() < dl and _test_tcp("127.0.0.1", int(port), timeout=0.25):
            time.sleep(0.15)
    pid_alive = is_portable_llm_process_alive(root)
    port_down = (not port) or (not _test_tcp("127.0.0.1", int(port), timeout=0.25))
    if not pid_alive:
        try:
            if pf.is_file():
                pf.unlink()
        except OSError:
            pass
    return bool(stopped and port_down and (not pid_alive))


def is_portable_llm_slot(slot: dict | None, portable_root: Path | None = None) -> bool:
    """Return True if this single LLM slot points to the managed LocalLLM (llama-server / llama.cpp) instance."""
    if not isinstance(slot, dict):
        return False
    import urllib.parse

    pllm_ports = {DEFAULT_PORT, 8088, 8080}
    if portable_root is not None:
        try:
            man = load_manifest(Path(portable_root))
            pllm_ports.add(int(man.get("port") or DEFAULT_PORT))
        except Exception:
            pass
    name = str(slot.get("name") or "").strip().lower()
    url = str(slot.get("base_url") or "").strip()
    external_markers = ("lm studio", "lmstudio", "strata", "ollama", "jan", "vllm", "anythingllm", "openrouter", "openai", "gemini", "anthropic", "claude", "groq", "deepseek", "mistral")
    if any(m in name for m in external_markers):
        return False
    if url:
        try:
            parsed = urllib.parse.urlparse(url)
            host = (parsed.hostname or "").strip().lower()
            port = parsed.port
            if host not in ("127.0.0.1", "localhost", "::1"):
                return False
            if port in (1234, 11434, 1337, 3001):
                return False
            if port in pllm_ports:
                return True
        except Exception:
            pass
    if any(k in name for k in ("localllm", "portable", "llama-server", "llama.cpp")):
        return True
    return False


def is_portable_llm_configured_in_slots(slots: list[dict], portable_root: Path) -> bool:
    """Return True if ANY configured LLM slot (enabled OR disabled) points to LocalLLM."""
    return any(is_portable_llm_slot(s, portable_root) for s in (slots or []))


def resolve_slot_local_llm_target(slot: dict | None, portable_root: Path) -> tuple[str | None, int | None]:
    """Resolve (model_filename, port) for a LocalLLM slot against downloaded GGUF models."""
    root = Path(portable_root)
    slot_port: int | None = None
    want_model = str((slot or {}).get("model") or "").strip().lower()
    raw_url = str((slot or {}).get("base_url") or "").strip()
    if raw_url:
        try:
            parsed = urllib.parse.urlparse(raw_url)
            if (parsed.hostname or "").strip().lower() in ("127.0.0.1", "localhost", "::1") and parsed.port:
                slot_port = int(parsed.port)
        except Exception:
            slot_port = None
    model_fname = ""
    if want_model:
        for mf in list_downloaded_models(root):
            cands = {
                str(mf.get("alias") or "").lower(),
                str(mf.get("name") or "").lower(),
                str(mf.get("filename") or "").lower(),
                Path(str(mf.get("filename") or "")).name.lower(),
                Path(str(mf.get("filename") or "")).stem.lower(),
            }
            if want_model in cands:
                model_fname = str(mf["filename"])
                break
    if not model_fname:
        best = pick_best_local_model(root)
        if best and best.get("filename"):
            model_fname = str(best["filename"])
    return (model_fname or None), slot_port


def ensure_portable_llm_running_on_startup(
    slots: list[dict],
    portable_root: Path,
    *,
    starter=None,
    running_checker=None,
    wait_ready_sec: float = 240.0,
    on_spawned: Callable[[], None] | None = None,
    stop_event: threading.Event | None = None,
) -> tuple[str, str]:
    """Ensure LocalLLM is started and HTTP-ready on app startup whenever configured (or installed with a model).

    Returns (status_code, detail) where status_code is one of:
    'not_used', 'not_installed', 'no_model', 'already_running', 'started', 'error'.
    """
    root = Path(portable_root)
    local_slot = next((s for s in (slots or []) if is_portable_llm_slot(s, root)), None)
    if local_slot is None:
        return "not_used", "LocalLLM is not configured in any LLM slot."
    if starter is None and not llama_server_exe(root).is_file():
        return "not_installed", "LocalLLM binary is not installed yet."
    model_fname, slot_port = resolve_slot_local_llm_target(local_slot, root)
    chk_ready = running_checker or (lambda r: is_portable_llm_ready(r, port=slot_port))
    chk_tcp = running_checker or (lambda r: is_portable_llm_running(r, port=slot_port))
    if chk_ready(root):
        return "already_running", "LocalLLM is already running."
    if starter is None:
        man = load_manifest(root)
        if not (model_fname or str(man.get("active_model") or "").strip() or list_downloaded_models(root)):
            return "no_model", "No GGUF model downloaded yet for LocalLLM."
    spawn_notified = [False]

    def _notify_spawned() -> None:
        if on_spawned is not None and not spawn_notified[0]:
            spawn_notified[0] = True
            try:
                on_spawned()
            except Exception:
                pass

    start_fn = starter or (lambda r: start_portable_llm(r, model_filename=model_fname, port=slot_port, on_spawned=_notify_spawned))
    try:
        msg = str(start_fn(root) or "LocalLLM started.")
    except Exception as ex:
        return "error", f"Failed to start LocalLLM on startup: {ex}"
    _notify_spawned()
    deadline = time.time() + max(0.0, float(wait_ready_sec))
    while time.time() < deadline:
        if stop_event is not None and stop_event.is_set():
            return "started", f"{msg} (closing)"
        if chk_ready(root):
            return "started", msg
        if starter is None and not is_portable_llm_process_alive(root) and not chk_tcp(root):
            tail = ""
            try:
                lp = server_log_path(root)
                if lp.is_file():
                    tail = lp.read_text(encoding="utf-8", errors="ignore")[-240:].strip()
            except Exception:
                pass
            return "error", f"LocalLLM exited while loading model. {tail}".strip()
        time.sleep(0.4)
    return ("started", msg) if chk_ready(root) else ("started", f"{msg} (warming up)")


def expand_portable_llm_context(
    portable_root: Path,
    slot: dict | None,
    required_tokens: int,
    *,
    wait_ready_sec: float = 75.0,
    on_status: Callable[[str], None] | None = None,
    hw_override: dict | None = None,
    meta_reader: Callable[[int], tuple[int, int]] | None = None,
    starter: Callable[..., str] | None = None,
    stopper: Callable[..., bool] | None = None,
    ready_checker: Callable[[Path, int | None], bool] | None = None,
) -> tuple[bool, int, str]:
    """Safely auto-expand managed LocalLLM's --ctx-size when a session exceeds its current window (Option A).

    Strictly refuses external/non-LocalLLM servers and rolls back cleanly to the previous working ctx_size on failure.
    Returns (expanded_ok, effective_ctx_tokens, detail_message).
    """
    root = Path(portable_root)
    if not is_portable_llm_slot(slot, root):
        return False, 0, "Slot is an external server; cannot manage context size."
    if starter is None and not llama_server_exe(root).is_file():
        return False, 0, "Managed LocalLLM binary not installed."

    man = load_manifest(root)
    model_fname, slot_port = resolve_slot_local_llm_target(slot, root)
    eff_port = int(slot_port or man.get("port") or DEFAULT_PORT)
    mpath = models_dir(root) / Path(model_fname or man.get("active_model") or "")
    model_gb = round(mpath.stat().st_size / (1024 ** 3), 2) if mpath.is_file() else 0.0

    read_meta = meta_reader or (lambda p: get_running_model_ctx_meta(p))
    live_ctx, train_ctx = read_meta(eff_port)
    prev_ctx = int(live_ctx or man.get("ctx_size") or (slot or {}).get("context_window") or DEFAULT_CTX_SIZE)
    hw = hw_override if hw_override is not None else detect_host_hardware(root)
    _init_c, max_safe_ctx = compute_local_ctx_limits(hw, model_size_gb=model_gb, n_ctx_train=train_ctx)

    req_with_headroom = int(max(int(required_tokens or 0), prev_ctx + 1) * 1.25)
    target_ctx = 0
    for tier in LOCAL_CTX_TIERS:
        if tier > prev_ctx and tier <= max_safe_ctx and tier >= req_with_headroom:
            target_ctx = tier
            break
    if target_ctx == 0 and max_safe_ctx > prev_ctx:
        target_ctx = max_safe_ctx
    if target_ctx <= prev_ctx:
        return False, prev_ctx, f"LocalLLM already at safe max context ({prev_ctx:,} tok)."

    if on_status:
        try:
            on_status(f"Auto-expanding LocalLLM context: {prev_ctx:,} → {target_ctx:,} tok...")
        except Exception:
            pass

    stop_fn = stopper or (lambda r, port=None: stop_portable_llm(r, port=port))
    start_fn = starter or (lambda r, **kw: start_portable_llm(r, **kw))
    chk_ready = ready_checker or (lambda r, p: is_portable_llm_ready(r, port=p))

    def _wait_ready(timeout_s: float) -> bool:
        dl = time.time() + max(0.5, float(timeout_s))
        while time.time() < dl:
            if chk_ready(root, eff_port):
                return True
            if starter is None and not is_portable_llm_process_alive(root) and not is_portable_llm_running(root, port=eff_port):
                return False
            time.sleep(0.35)
        return bool(chk_ready(root, eff_port))

    try:
        stop_fn(root, port=eff_port)
        time.sleep(0.35)
        start_fn(root, model_filename=model_fname, port=eff_port, ctx_size=target_ctx)
        if _wait_ready(wait_ready_sec):
            new_live, _ = read_meta(eff_port)
            eff_new = int(new_live or target_ctx)
            save_manifest(root, {"ctx_size": eff_new})
            return True, eff_new, f"Auto-expanded LocalLLM context: {prev_ctx:,} → {eff_new:,} tok."
        raise RuntimeError(f"Timed out waiting for LocalLLM at ctx={target_ctx:,}")
    except Exception as ex:
        # Roll back cleanly to previous working ctx_size so the user is never left offline
        try:
            stop_fn(root, port=eff_port)
            time.sleep(0.25)
            save_manifest(root, {"ctx_size": prev_ctx})
            start_fn(root, model_filename=model_fname, port=eff_port, ctx_size=prev_ctx)
            _wait_ready(min(45.0, float(wait_ready_sec)))
        except Exception:
            pass
        return False, prev_ctx, f"LocalLLM expansion to {target_ctx:,} tok failed ({str(ex)[:120]}); rolled back to {prev_ctx:,} tok."


def get_portable_llm_status(portable_root: Path) -> tuple[str, str]:
    """Return Software-tab (state, badge_label) for the portable_llm catalog item."""
    root = Path(portable_root)
    exe = llama_server_exe(root)
    if not exe.is_file():
        return "missing", "Not Installed (Portable Only)"
    man = load_manifest(root)
    port = int(man.get("port") or DEFAULT_PORT)
    if _test_tcp("127.0.0.1", port, timeout=0.45):
        alias = man.get("active_alias") or "model"
        return "ok", f"Running :{port} ({alias})"
    models = list_downloaded_models(root)
    if not models:
        return "stopped", "Installed (No Model - Click Models)"
    return "stopped", f"Not Running (:{port})"


def get_portable_llm_health(portable_root: Path, upd: dict | None = None) -> str:
    """Detailed hover diagnostic string for the Software tab Setup Log."""
    root = Path(portable_root)
    man = load_manifest(root)
    hw = detect_host_hardware(root)
    sel_gpu = resolve_selected_gpu(hw, man)
    exe = llama_server_exe(root)
    ddg_ok = ddg_mcp_exe(root).is_file() or ddg_venv_python(root).is_file()
    models = list_downloaded_models(root)
    port = int(man.get("port") or DEFAULT_PORT)
    running = _test_tcp("127.0.0.1", port, timeout=0.5)
    gpus_str = ", ".join(f"{g['device_id']}: {g['name']} ({g['vram_total_gb']} GB)" for g in (hw.get("gpus") or [])) or "CPU Only"
    lines = [
        "--- Health Diagnostics: Portable LLM + Web Search (llama-server + DDG, Portable Only) ---",
        f"  Install Mode : Portable Only ({portable_llm_dir(root)})",
        f"  Host Hardware: {hw['ram_total_gb']} GB RAM | GPUs: {gpus_str}",
        f"  Selected GPU : {sel_gpu['label']}",
        f"  llama-server : {'OK (' + (man.get('llama_tag') or 'installed') + ', ' + (man.get('backend') or 'vulkan') + ')' if exe.is_file() else 'Not Installed'}",
        f"  DuckDuckGo   : {'OK (Portable venv MCP ready)' if ddg_ok else 'Not Installed'}",
        f"  Local Models : {len(models)} downloaded | Active: {man.get('active_model') or '(none - click Models)'}",
        f"  API Endpoint : http://127.0.0.1:{port}/v1 ({'ONLINE' if running else 'Stopped'})",
    ]
    if upd and upd.get("has_update"):
        lines.append(f"  Update Avail : {upd.get('current')} -> {upd.get('latest')}")
    return "\n".join(lines)


def check_portable_llm_update(portable_root: Path) -> dict:
    """Compare installed llama.cpp build tag (bNNNNN) against latest GitHub binary release."""
    root = Path(portable_root)
    if not llama_server_exe(root).is_file():
        return {"has_update": False}
    man = load_manifest(root)
    cur = str(man.get("llama_tag") or "").strip()
    try:
        latest_tag, _, _ = resolve_llama_release_asset(backend=man.get("backend") or "vulkan")
        cur_num = int(re.sub(r"\D", "", cur) or "0")
        lat_num = int(re.sub(r"\D", "", latest_tag) or "0")
        if lat_num > cur_num and latest_tag:
            return {"has_update": True, "current": cur or "installed", "latest": latest_tag}
    except Exception:
        pass
    return {"has_update": False, "current": cur}


# ===========================================================================
# LLM & Model Discovery (absorbed from hub_llm_discovery.py)
# ===========================================================================

import concurrent.futures
import ipaddress
import json
import re
import socket
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


LOCAL_LLM_PORTS: tuple[tuple[int, str], ...] = (
    (11438, "LocalLLM"),
    (8080, "llama.cpp"),
    (11434, "Ollama"),
    (1234, "LM Studio"),
    (8000, "OpenAI-Compatible"),
)
LAN_LLM_PORTS: tuple[tuple[int, str], ...] = (
    (11434, "Ollama"),
    (8080, "llama.cpp"),
    (1234, "LM Studio"),
    (8000, "OpenAI-Compatible"),
)
APP_ROOT_RUNTIME_IGNORES: tuple[str, ...] = (
    "Software/",
    "Data/",
    "LocalLLM/",
    "Logs/",
    "History/",
    "Releases/",
    "Archive/",
    "*.exe",
    "*.gguf",
    "*.gguf.part",
    "*.dpapi",
    "*.db",
    "*.db-wal",
    "*.db-shm",
)

_IPV4_RE = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b")


def _tcp_open(host: str, port: int, timeout: float = 0.45) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def _http_get_json(url: str, *, headers: dict[str, str] | None = None, timeout: float = 1.5) -> dict | list | None:
    req = urllib.request.Request(url, headers=headers or {"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if int(getattr(resp, "status", 200)) >= 400:
                return None
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None


def _is_private_unicast_ipv4(ip_str: str) -> bool:
    try:
        ip = ipaddress.IPv4Address(ip_str)
    except ValueError:
        return False
    if not ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
        return False
    return int(ip_str.rsplit(".", 1)[-1]) not in (0, 255)


def list_arp_lan_hosts(*, limit: int = 24) -> list[str]:
    """Read OS ARP cache for active private LAN IPv4 neighbors (zero network sweep traffic)."""
    try:
        res = subprocess.run(
            ["arp", "-a"], capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=2.5, creationflags=_NO_WIN,
        )
        raw = res.stdout or ""
    except Exception:
        return []
    own_ips: set[str] = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            own_ips.add(str(info[4][0]))
    except Exception:
        pass
    hosts: list[str] = []
    seen: set[str] = set()
    for line in raw.splitlines():
        low = line.lower()
        if "interface:" in low or "static" in low:
            continue
        m = _IPV4_RE.search(line)
        if not m:
            continue
        ip_s = m.group(1)
        if ip_s in own_ips or ip_s in seen or not _is_private_unicast_ipv4(ip_s):
            continue
        seen.add(ip_s)
        hosts.append(ip_s)
        if len(hosts) >= max(1, int(limit)):
            break
    return hosts


def _probe_single_server(host: str, port: int, label_hint: str, *, tier: str, timeout: float = 0.55) -> dict | None:
    if not _tcp_open(host, port, timeout=timeout):
        return None
    origin = f"http://{host}:{port}"
    models: list[str] = []
    engine = label_hint
    http_t = max(1.2, timeout * 2.5)
    doc = _http_get_json(f"{origin}/v1/models", timeout=http_t)
    if isinstance(doc, dict) and isinstance(doc.get("data"), list):
        models = [str(m.get("id") or "").strip() for m in doc["data"] if isinstance(m, dict) and str(m.get("id") or "").strip()]
    if port == 11434 or not models:
        tdoc = _http_get_json(f"{origin}/api/tags", timeout=http_t)
        if isinstance(tdoc, dict) and isinstance(tdoc.get("models"), list):
            engine = "Ollama"
            for m in tdoc["models"]:
                if isinstance(m, dict):
                    om = str(m.get("name") or m.get("model") or "").strip()
                    if om and om not in models:
                        models.append(om)
    if not models and doc is None:
        hdoc = _http_get_json(f"{origin}/health", timeout=http_t)
        if not isinstance(hdoc, dict):
            return None
        engine = "llama.cpp"
    prefix = "Local" if tier == "Local" else f"LAN ({host})"
    return {
        "name": f"{prefix} {engine} (:{port})",
        "tier": tier,
        "provider": "openai",
        "host": host,
        "port": int(port),
        "base_url": f"{origin}/v1",
        "models": models,
        "engine": engine,
    }


def discover_llm_servers(
    *,
    timeout: float = 0.5,
    include_lan: bool = True,
    extra_hosts: list[str] | None = None,
    lan_hosts_override: list[str] | None = None,
    local_ports_override: tuple[tuple[int, str], ...] | None = None,
) -> list[dict]:
    """Auto-detect running LLM servers on localhost and active LAN ARP neighbors in parallel."""
    jobs: list[tuple[str, int, str, str]] = []
    for port, hint in (local_ports_override if local_ports_override is not None else LOCAL_LLM_PORTS):
        jobs.append(("127.0.0.1", port, hint, "Local"))
    lan_hosts: list[str] = []
    if include_lan:
        lan_hosts = list(lan_hosts_override) if lan_hosts_override is not None else list_arp_lan_hosts(limit=24)
    for eh in (extra_hosts or []):
        h = str(eh or "").strip()
        if h and h not in ("127.0.0.1", "localhost") and h not in lan_hosts:
            lan_hosts.append(h)
    for lh in lan_hosts:
        for port, hint in LAN_LLM_PORTS:
            jobs.append((lh, port, hint, "LAN"))

    found: list[dict] = []
    seen_urls: set[str] = set()
    max_workers = min(24, max(4, len(jobs)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = [ex.submit(_probe_single_server, h, p, hint, tier=t, timeout=timeout) for h, p, hint, t in jobs]
        for fut in concurrent.futures.as_completed(futs):
            try:
                rec = fut.result()
            except Exception:
                rec = None
            if rec and rec["base_url"] not in seen_urls:
                seen_urls.add(rec["base_url"])
                found.append(rec)
    _port_prio = {11438: 0, 8080: 1, 11434: 2, 1234: 3, 8000: 4}
    found.sort(key=lambda r: (0 if r["tier"] == "Local" else 1, _port_prio.get(int(r.get("port") or 0), 9), r["host"], int(r.get("port") or 0)))
    return found


def normalize_openai_base_url(raw_url: str) -> str:
    """Normalize a user-entered host/URL (e.g. '192.168.0.16:11434') into 'http://.../v1'."""
    s = (raw_url or "").strip().rstrip("/")
    if not s:
        return ""
    if not s.lower().startswith(("http://", "https://")):
        s = "http://" + s
    parsed = urllib.parse.urlparse(s)
    if not (parsed.path or "").rstrip("/"):
        return f"{s}/v1"
    return s


def probe_custom_llm_endpoint(
    base_url: str,
    *,
    provider: str = "openai",
    api_key: str = "",
    timeout: float = 4.0,
) -> dict:
    """Verify a user-entered localhost, LAN, or Cloud LLM endpoint and return available models."""
    prov = (provider or "openai").strip().lower()
    if prov == "gemini":
        if not (api_key or "").strip():
            return {"ok": False, "models": [], "base_url": "", "detail": "Google Gemini API key is required."}
        return {
            "ok": True,
            "models": ["gemini-2.5-pro", "gemini-2.5-flash", "gemini-2.0-flash"],
            "base_url": "",
            "detail": "Gemini API key captured (stored encrypted in Windows DPAPI).",
        }
    norm = normalize_openai_base_url(base_url)
    if not norm:
        return {"ok": False, "models": [], "base_url": "", "detail": "Server URL is required."}
    headers = {"Accept": "application/json"}
    if api_key and api_key.lower() != "none":
        headers["Authorization"] = f"Bearer {api_key}"
    models_url = norm if norm.endswith("/models") else f"{norm}/models"
    doc = _http_get_json(models_url, headers=headers, timeout=timeout)
    if isinstance(doc, dict) and isinstance(doc.get("data"), list):
        models = [str(m.get("id") or "").strip() for m in doc["data"] if isinstance(m, dict) and str(m.get("id") or "").strip()]
        return {"ok": True, "models": models, "base_url": norm, "detail": f"Connected ({len(models)} model(s) found)."}
    parsed = urllib.parse.urlparse(norm)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    tdoc = _http_get_json(f"{origin}/api/tags", headers=headers, timeout=timeout)
    if isinstance(tdoc, dict) and isinstance(tdoc.get("models"), list):
        models = [str(m.get("name") or m.get("model") or "").strip() for m in tdoc["models"] if isinstance(m, dict) and str(m.get("name") or m.get("model") or "").strip()]
        return {"ok": True, "models": models, "base_url": norm, "detail": f"Connected to Ollama ({len(models)} model(s) found)."}
    hdoc = _http_get_json(f"{origin}/health", timeout=timeout)
    if isinstance(hdoc, dict):
        return {"ok": True, "models": [], "base_url": norm, "detail": "Server reachable (choose or load a model)."}
    return {"ok": False, "models": [], "base_url": norm, "detail": f"Could not reach LLM endpoint at {norm}."}


def configure_primary_llm_slot(
    target_dir: str | Path,
    slot_cfg: dict[str, Any],
    *,
    api_key: str = "",
) -> dict[str, Any]:
    """Persist verified LLM 1 into <target_dir>\\Data\\hub.db and encrypt any API key in Data\\vault.dpapi."""
    import storage as hdb
    import storage as vault

    root = Path(target_dir).resolve()
    data_dir = root / "Data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "hub.db"
    vault_path = data_dir / "vault.dpapi"
    hdb.init_db(db_path=db_path)

    prov = str(slot_cfg.get("provider") or "openai").strip().lower()
    tier = str(slot_cfg.get("tier") or "Local").strip() or "Local"
    base_url = str(slot_cfg.get("base_url") or "").strip()
    model = str(slot_cfg.get("model") or "").strip()
    name = str(slot_cfg.get("name") or f"{tier} LLM 1").strip()
    ctx = int(slot_cfg.get("context_window") or (1000000 if tier == "Cloud" else 65536))
    rec = hdb.save_llm_slot(
        slot=1,
        name=name,
        tier=tier,
        provider=prov,
        base_url=base_url,
        model=model,
        context_window=ctx,
        enabled=True,
        db_path=db_path,
    )
    # First-Run Setup configures LLM 1 only; ensure unconfigured LLM 2 / LLM 3 placeholders are not listed on first run
    hdb.delete_llm_slots_above(1, db_path=db_path)
    if (api_key or "").strip():
        vault.save_api_key("llm_slot_1", api_key.strip(), vault_path=vault_path)
        vault.save_api_key(prov, api_key.strip(), vault_path=vault_path)
    return rec


def initialize_default_root_project(
    target_dir: str | Path,
    *,
    llm_slots: list[dict[str, Any]] | None = None,
    project_type: str = "IT Services",
    project_dir: str | Path | None = None,
    subcategories: list[str] | tuple[str, ...] | None = None,
    custom_project_types: list[str] | tuple[str, ...] | None = None,
    detected_tools: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Initialize the chosen Target Project Folder (defaulting to <target_dir>) with Project Type & Focus Areas."""
    import storage as hdb
    import workspace as proj
    import cline as hsk

    root = Path(target_dir).resolve()
    proj_root = Path(project_dir).resolve() if (project_dir and str(project_dir).strip()) else root
    proj_root.mkdir(parents=True, exist_ok=True)
    raw_pt_in = str(project_type or "IT Services").strip() or "IT Services"
    is_all_services = (raw_pt_in.lower() == "all services")
    if is_all_services:
        hi_ptype = "IT Services"
        extra_pts = [p for p in proj.HIGH_LEVEL_PROJECT_TYPES if p != hi_ptype]
        norm_subs = [
            s for p in proj.HIGH_LEVEL_PROJECT_TYPES
            for s in list((proj.PROJECT_TAXONOMY.get(p) or {}).keys())[:1]
        ]
    else:
        hi_ptype, norm_subs = proj.normalize_project_type_and_subcategories(raw_pt_in, subcategories)
        extra_pts = []
    data_dir = root / "Data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "hub.db"
    hdb.init_db(db_path=db_path)

    for ct in (custom_project_types or ()):
        clean_ct = str(ct or "").strip()
        if clean_ct and clean_ct not in proj.HIGH_LEVEL_PROJECT_TYPES and clean_ct.lower() != "all services":
            try:
                hdb.add_custom_project_type(clean_ct, db_path=db_path)
            except Exception:
                pass
    if hi_ptype not in proj.HIGH_LEVEL_PROJECT_TYPES:
        try:
            hdb.add_custom_project_type(hi_ptype, db_path=db_path)
        except Exception:
            pass

    slots = list(llm_slots) if llm_slots is not None else hdb.load_llm_slots(db_path=db_path, seed_defaults=False)
    pname = proj_root.name.strip() or "AI Primer Agent"
    extra_ign = list(APP_ROOT_RUNTIME_IGNORES) if proj_root == root else []
    info = proj.create_project(
        str(proj_root),
        hi_ptype,
        project_name=pname,
        description=f"Initial {'All Services (IT Services, Software Application, WordPress & Websites)' if is_all_services else hi_ptype} project ({proj_root}).",
        llm_slots=slots,
        extra_ignores=extra_ign,
        extra_platforms=extra_pts,
    )
    try:
        hsk.supplement_project_connectors(proj_root, [hi_ptype] + extra_pts, [], portable_root=root, enable_mcps=False)
    except Exception:
        pass
    try:
        hdb.sync_project_from_disk(str(proj_root), db_path=db_path)
        if norm_subs:
            hdb.set_project_properties(str(proj_root), subcategories=norm_subs, db_path=db_path)
        if detected_tools:
            clean_dt = {str(k): v for k, v in detected_tools.items() if str(k).strip() and v}
            if clean_dt:
                hdb.set_kv("detected_tools_json", json.dumps(clean_dt, indent=2), db_path=db_path)
    except Exception:
        pass
    state_p = data_dir / "state.json"
    st_doc: dict[str, Any] = {}
    if state_p.is_file():
        try:
            st_doc = json.loads(state_p.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            st_doc = {}
    st_doc["last_project_dir"] = str(proj_root)
    st_doc["last_topic"] = hi_ptype
    recents = [str(x) for x in (st_doc.get("recent_projects") or []) if str(x).strip()]
    recents = [str(proj_root)] + [r for r in recents if r.lower() != str(proj_root).lower()]
    st_doc["recent_projects"] = recents[:10]
    state_p.write_text(json.dumps(st_doc, indent=2), encoding="utf-8")
    return info


# ===========================================================================
# Local/LAN/Cloud Auto-Router Proxy (absorbed from hub_auto_router.py)
# ===========================================================================

import hashlib
import http.client
import http.server
import json
import queue
import re
import socket
import socketserver
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable

import workspace as bk

AUTO_ROUTER_MODEL_ID = "auto-router"
AUTO_ROUTER_API_KEY = "auto-router-local"

_OVERRIDE_RE = re.compile(r"(?i)(?:^|\s)@(llm[123]|local|lan|cloud)\b")
_CTX_OVERFLOW_STATUS_RE = re.compile(r"(?i)(context\s+(?:length|size|window)|exceeds.*context|too\s+many\s+tokens)")
_COOLDOWN_SEC = 30.0
_THINK_BLOCK_RE = re.compile(r"(?is)<(?:think|thought|reasoning)>.*?</(?:think|thought|reasoning)>\s*")
_THINK_OPEN_TAGS = ("<think>", "<thought>", "<reasoning>")


def strip_thinking_from_text(text: str) -> str:
    """Remove <think>...</think> / <thought>...</thought> blocks from a completed text response."""
    if not text:
        return ""
    cleaned = _THINK_BLOCK_RE.sub("", text)
    low = cleaned.lstrip().lower()
    for ot in _THINK_OPEN_TAGS:
        if low.startswith(ot):
            return ""
    return cleaned.lstrip("\r\n") if cleaned != text else cleaned


def filter_non_streaming_response(raw_bytes: bytes, *, hide_thinking: bool) -> bytes:
    """Strip reasoning fields and <think>...</think> blocks from non-streaming OpenAI JSON when hide_thinking=True."""
    if not hide_thinking or not raw_bytes:
        return raw_bytes
    try:
        doc = json.loads(raw_bytes.decode("utf-8", errors="replace"))
    except Exception:
        return raw_bytes
    if not isinstance(doc, dict) or not isinstance(doc.get("choices"), list):
        return raw_bytes
    changed = False
    for ch in doc["choices"]:
        msg = ch.get("message") if isinstance(ch, dict) else None
        if not isinstance(msg, dict):
            continue
        for rkey in ("reasoning_content", "reasoning", "thought"):
            if rkey in msg:
                msg.pop(rkey, None)
                changed = True
        if isinstance(msg.get("content"), str):
            cleaned = strip_thinking_from_text(msg["content"])
            if cleaned != msg["content"]:
                msg["content"] = cleaned
                changed = True
    return json.dumps(doc, ensure_ascii=False).encode("utf-8") if changed else raw_bytes


class _ThinkingStreamFilter:
    """Chunk-boundary-safe SSE filter stripping reasoning_content & <think>...</think> when hide_thinking=True."""

    def __init__(self, *, hide_thinking: bool = True) -> None:
        self.hide_thinking = bool(hide_thinking)
        self._in_think_tag: str = ""
        self._pending: str = ""
        self.saw_reasoning: bool = False
        self.saw_content: bool = False
        self.think_chars: int = 0

    def _filter_content_chunk(self, text: str) -> str:
        if not text:
            return ""
        buf = self._pending + text
        self._pending = ""
        out_parts: list[str] = []
        while buf:
            low = buf.lower()
            if self._in_think_tag:
                close_tag = f"</{self._in_think_tag}>"
                idx = low.find(close_tag)
                if idx >= 0:
                    self.think_chars += idx
                    buf = buf[idx + len(close_tag):].lstrip("\r\n")
                    self._in_think_tag = ""
                    continue
                keep = len(close_tag) - 1
                if len(buf) > keep:
                    self.think_chars += len(buf) - keep
                    self._pending = buf[-keep:]
                else:
                    self._pending = buf
                break
            earliest_idx, earliest_tag = -1, ""
            for ot in _THINK_OPEN_TAGS:
                i = low.find(ot)
                if i >= 0 and (earliest_idx < 0 or i < earliest_idx):
                    earliest_idx, earliest_tag = i, ot
            if earliest_idx >= 0:
                if earliest_idx > 0:
                    out_parts.append(buf[:earliest_idx])
                self._in_think_tag = earliest_tag[1:-1]
                self.saw_reasoning = True
                buf = buf[earliest_idx + len(earliest_tag):]
                continue
            max_hold = 0
            for ot in _THINK_OPEN_TAGS:
                for k in range(1, len(ot)):
                    if low.endswith(ot[:k]):
                        max_hold = max(max_hold, k)
            if max_hold > 0:
                out_parts.append(buf[:-max_hold])
                self._pending = buf[-max_hold:]
            else:
                out_parts.append(buf)
            break
        return "".join(out_parts)

    def flush_content(self) -> str:
        if self._in_think_tag:
            self._pending = ""
            return ""
        rem = self._pending
        self._pending = ""
        return rem

    def process_sse_data_json(self, obj: dict[str, Any]) -> tuple[dict[str, Any] | None, bool]:
        choices = obj.get("choices")
        if not isinstance(choices, list) or not choices:
            return obj, False
        thinking_chunk, new_choices, any_meaningful = False, [], False
        for ch in choices:
            if not isinstance(ch, dict):
                new_choices.append(ch)
                any_meaningful = True
                continue
            ch_c = dict(ch)
            delta = ch_c.get("delta")
            if isinstance(delta, dict):
                d_c = dict(delta)
                for rkey in ("reasoning_content", "reasoning", "thought"):
                    if d_c.get(rkey):
                        self.saw_reasoning = True
                        self.think_chars += len(str(d_c[rkey]))
                        thinking_chunk = True
                        if self.hide_thinking:
                            d_c.pop(rkey, None)
                cval = d_c.get("content")
                if isinstance(cval, str) and cval:
                    if self.hide_thinking:
                        filtered = self._filter_content_chunk(cval)
                        if not filtered and (self._in_think_tag or self._pending):
                            thinking_chunk = True
                            d_c.pop("content", None)
                        elif filtered:
                            d_c["content"] = filtered
                            self.saw_content = True
                        else:
                            d_c.pop("content", None)
                    else:
                        if any(ot in cval.lower() for ot in _THINK_OPEN_TAGS):
                            self.saw_reasoning = True
                            thinking_chunk = True
                        else:
                            self.saw_content = True
                elif cval is None and "content" in d_c and thinking_chunk and self.hide_thinking:
                    d_c.pop("content", None)
                if d_c.get("tool_calls") or d_c.get("function_call") or d_c.get("content"):
                    self.saw_content = True
                    any_meaningful = True
                elif ch_c.get("finish_reason") is not None or (
                    not self.hide_thinking and any(d_c.get(k) for k in ("reasoning_content", "reasoning", "thought"))
                ):
                    any_meaningful = True
                elif d_c.get("role") and not thinking_chunk:
                    any_meaningful = True
                ch_c["delta"] = d_c
            else:
                any_meaningful = True
            new_choices.append(ch_c)
        if not any_meaningful and self.hide_thinking:
            return None, thinking_chunk
        out = dict(obj)
        out["choices"] = new_choices
        return out, thinking_chunk


class _ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def estimate_payload_tokens(body: dict[str, Any]) -> int:
    """Estimate prompt + history + tool-schema tokens conservatively (~3.3 chars/tok for JSON+code+tools)."""
    try:
        raw_msgs = json.dumps(body.get("messages") or [], ensure_ascii=False)
        raw_tools = json.dumps(body.get("tools") or body.get("functions") or [], ensure_ascii=False)
    except Exception:
        raw_msgs, raw_tools = str(body.get("messages") or ""), ""
    total_chars = len(raw_msgs) + len(raw_tools)
    return max(64, (total_chars * 10) // 33)


def _extract_message_texts(body: dict[str, Any]) -> tuple[str, str, str]:
    """Return (latest_user_text, non_tool_text, tool_text) cleanly from OpenAI messages[]."""
    msgs = body.get("messages") or []
    non_tool_parts: list[str] = []
    tool_parts: list[str] = []
    last_user = ""
    for m in msgs:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "")
        content = m.get("content")
        if isinstance(content, str):
            txt = content
        elif isinstance(content, list):
            txt = "\n".join(
                str(p.get("text") or p.get("content") or "")
                for p in content if isinstance(p, dict)
            )
        else:
            txt = ""
        if txt:
            if role == "tool":
                tool_parts.append(txt)
            else:
                non_tool_parts.append(txt)
                if role == "user":
                    last_user = txt
    return last_user.strip(), "\n".join(non_tool_parts), "\n".join(tool_parts)


def _extract_texts(body: dict[str, Any]) -> tuple[str, str]:
    """Return (latest_user_text, full_conversation_text) cleanly from OpenAI messages[]."""
    last_user, non_tool, tool_txt = _extract_message_texts(body)
    full = f"{non_tool}\n{tool_txt}".strip() if tool_txt else non_tool
    return last_user, full


def _detect_inline_override(user_text: str) -> str:
    m = _OVERRIDE_RE.search(user_text or "")
    return m.group(1).lower() if m else ""


def _strip_inline_override(body: dict[str, Any]) -> None:
    """Remove leading @llmN/@local/@lan/@cloud routing hint from the last user message cleanly."""
    msgs = body.get("messages")
    if not isinstance(msgs, list):
        return
    for m in reversed(msgs):
        if isinstance(m, dict) and m.get("role") == "user" and isinstance(m.get("content"), str):
            cleaned = _OVERRIDE_RE.sub("", m["content"]).strip()
            if cleaned:
                m["content"] = cleaned
            return


def sanitize_openai_tools_payload(body: dict[str, Any]) -> dict[str, Any]:
    """Ensure every OpenAI/Ollama tool parameter schema has a valid dict ``properties`` (fixes Ollama strict schema errors)."""
    from mcp import normalize_json_schema

    tools = body.get("tools")
    if isinstance(tools, list):
        clean_tools = []
        for item in tools:
            if isinstance(item, dict) and isinstance(item.get("function"), dict):
                fn = dict(item["function"])
                params = fn.get("parameters")
                if not isinstance(params, dict):
                    params = {"type": "object", "properties": {}}
                else:
                    params = normalize_json_schema(params)
                    if "type" not in params:
                        params["type"] = "object"
                    if not isinstance(params.get("properties"), dict):
                        params["properties"] = {}
                fn["parameters"] = params
                clean_tools.append(dict(item, function=fn))
            else:
                clean_tools.append(item)
        body["tools"] = clean_tools
    funcs = body.get("functions")
    if isinstance(funcs, list):
        clean_funcs = []
        for fn in funcs:
            if isinstance(fn, dict):
                fn_c = dict(fn)
                params = fn_c.get("parameters")
                if not isinstance(params, dict):
                    params = {"type": "object", "properties": {}}
                else:
                    params = normalize_json_schema(params)
                    if "type" not in params:
                        params["type"] = "object"
                    if not isinstance(params.get("properties"), dict):
                        params["properties"] = {}
                fn_c["parameters"] = params
                clean_funcs.append(fn_c)
            else:
                clean_funcs.append(fn)
        body["functions"] = clean_funcs
    return body


_GEMINI_DROP_TOP_KEYS = (
    "stream_options", "store", "parallel_tool_calls", "prompt_cache_key",
    "service_tier", "user", "metadata", "presence_penalty", "frequency_penalty",
    "logprobs", "top_logprobs", "logit_bias", "reasoning_effort", "prediction",
    "modalities", "audio",
)
_GEMINI_DROP_SCHEMA_KEYS = (
    "$schema", "$id", "$defs", "definitions", "additionalProperties",
    "default", "const", "examples", "exclusiveMinimum", "exclusiveMaximum",
    "minLength", "maxLength", "pattern", "format", "uniqueItems",
    "minProperties", "maxProperties", "propertyNames",
)


def _sanitize_gemini_schema(node: Any) -> Any:
    """Recursively strip JSON Schema keys rejected by Google Gemini's /v1beta/openai endpoint."""
    if isinstance(node, list):
        return [_sanitize_gemini_schema(x) for x in node]
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    for k, v in node.items():
        if k in _GEMINI_DROP_SCHEMA_KEYS:
            continue
        if k == "type" and isinstance(v, list):
            non_null = [t for t in v if str(t).lower() != "null"]
            out[k] = non_null[0] if non_null else "string"
        elif k in ("anyOf", "oneOf") and isinstance(v, list):
            # Pick first concrete non-null branch cleanly if Gemini-incompatible union
            non_null = [b for b in v if isinstance(b, dict) and str(b.get("type", "")).lower() != "null"]
            if non_null and isinstance(non_null[0], dict):
                merged = _sanitize_gemini_schema(non_null[0])
                if isinstance(merged, dict):
                    out.update(merged)
        elif k == "properties" and isinstance(v, dict):
            out[k] = {pk: _sanitize_gemini_schema(pv) for pk, pv in v.items()}
        elif k == "enum" and isinstance(v, list):
            clean_enum = [str(e) for e in v if e is not None]
            if clean_enum:
                out[k] = clean_enum
        else:
            out[k] = _sanitize_gemini_schema(v)
    if out.get("type") == "object" and not isinstance(out.get("properties"), dict):
        out["properties"] = {}
    return out


_GEMINI_DUMMY_THOUGHT_SIG = "skip_thought_signature_validator"


def _capture_thought_signatures(
    obj: dict[str, Any],
    cache: dict[str, dict[str, Any]],
    *,
    idx_to_id: dict[int, str] | None = None,
    lock: threading.Lock | None = None,
) -> None:
    """Extract and cache Gemini extra_content.google.thought_signature keyed by tool_call.id from SSE/JSON responses."""
    if not isinstance(obj, dict):
        return
    choices = obj.get("choices")
    if not isinstance(choices, list):
        return
    for ch in choices:
        if not isinstance(ch, dict):
            continue
        for container_key in ("delta", "message"):
            cont = ch.get(container_key)
            if not isinstance(cont, dict):
                continue
            tcs = cont.get("tool_calls")
            if not isinstance(tcs, list):
                continue
            for pos, tc in enumerate(tcs):
                if not isinstance(tc, dict):
                    continue
                idx_val = tc.get("index")
                t_idx = int(idx_val) if isinstance(idx_val, int) else pos
                tc_id = str(tc.get("id") or "").strip()
                if tc_id and idx_to_id is not None:
                    idx_to_id[t_idx] = tc_id
                elif not tc_id and idx_to_id is not None:
                    tc_id = idx_to_id.get(t_idx, "")
                if not tc_id:
                    continue
                extra = tc.get("extra_content")
                sig = ""
                if isinstance(extra, dict):
                    g = extra.get("google")
                    if isinstance(g, dict) and g.get("thought_signature"):
                        sig = str(g["thought_signature"])
                if not sig and tc.get("thought_signature"):
                    sig = str(tc["thought_signature"])
                if sig:
                    entry = {"google": {"thought_signature": sig}}
                    if lock is not None:
                        with lock:
                            cache[tc_id] = entry
                            if len(cache) > 500:
                                for old_k in list(cache.keys())[:-400]:
                                    cache.pop(old_k, None)
                    else:
                        cache[tc_id] = entry


def sanitize_payload_for_provider(
    body: dict[str, Any],
    provider: str,
    base_url: str = "",
    *,
    thought_sig_cache: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Normalize an OpenAI chat/completions payload for the target upstream (Ollama/llama.cpp/Google Gemini)."""
    cleaned = sanitize_openai_tools_payload(dict(body))
    is_gemini = (provider or "").strip().lower() == "gemini" or ("/v1beta/openai" in (base_url or "").lower())
    if not is_gemini:
        return cleaned
    for dk in _GEMINI_DROP_TOP_KEYS:
        cleaned.pop(dk, None)
    if "max_completion_tokens" in cleaned:
        mct = cleaned.pop("max_completion_tokens")
        if "max_tokens" not in cleaned and mct:
            cleaned["max_tokens"] = mct
    sig_cache = thought_sig_cache or {}
    # Clean messages (Gemini rejects developer role & requires extra_content.google.thought_signature on assistant tool_calls)
    msgs = cleaned.get("messages")
    if isinstance(msgs, list):
        clean_msgs: list[dict[str, Any]] = []
        for m in msgs:
            if not isinstance(m, dict):
                continue
            mc = dict(m)
            for rk in ("reasoning_content", "reasoning", "thought", "reasoning_details"):
                mc.pop(rk, None)
            if mc.get("role") == "developer":
                mc["role"] = "system"
            if mc.get("content") is None and not mc.get("tool_calls"):
                mc["content"] = ""
            if mc.get("role") == "assistant" and isinstance(mc.get("tool_calls"), list):
                new_tcs = []
                for tc_i, tc in enumerate(mc["tool_calls"]):
                    if not isinstance(tc, dict):
                        new_tcs.append(tc)
                        continue
                    tcc = dict(tc)
                    extra = tcc.get("extra_content")
                    has_sig = (
                        isinstance(extra, dict)
                        and isinstance(extra.get("google"), dict)
                        and bool(extra["google"].get("thought_signature"))
                    )
                    if not has_sig:
                        tc_id = str(tcc.get("id") or "").strip()
                        cached = sig_cache.get(tc_id) if tc_id else None
                        if isinstance(cached, dict):
                            tcc["extra_content"] = {"google": dict(cached.get("google") or {})}
                        elif tc_i == 0:
                            # Official Gemini bypass sentinel for tool calls missing thought_signature (e.g. from OpenAI client / non-Gemini turn)
                            tcc["extra_content"] = {"google": {"thought_signature": _GEMINI_DUMMY_THOUGHT_SIG}}
                    new_tcs.append(tcc)
                mc["tool_calls"] = new_tcs
            clean_msgs.append(mc)
        cleaned["messages"] = clean_msgs
    if isinstance(cleaned.get("tools"), list):
        g_tools = []
        for item in cleaned["tools"]:
            if isinstance(item, dict) and isinstance(item.get("function"), dict):
                fn = dict(item["function"])
                fn.pop("strict", None)
                if isinstance(fn.get("parameters"), dict):
                    fn["parameters"] = _sanitize_gemini_schema(fn["parameters"])
                g_tools.append({"type": "function", "function": fn})
            else:
                g_tools.append(item)
        cleaned["tools"] = g_tools
    return cleaned


def summarize_exchange_payload(body: dict[str, Any], *, include_full_on_error: bool = False) -> dict[str, Any]:
    """Build a compact, secret-redacted diagnostic summary of a Cline<->LLM request payload."""
    msgs = body.get("messages") or []
    tools = body.get("tools") or body.get("functions") or []
    last_u, _ = _extract_texts(body)
    role_counts: dict[str, int] = {}
    for m in msgs:
        if isinstance(m, dict):
            r = str(m.get("role") or "unknown")
            role_counts[r] = role_counts.get(r, 0) + 1
    summary: dict[str, Any] = {
        "top_keys": sorted(str(k) for k in body.keys()),
        "stream": bool(body.get("stream")),
        "message_count": len(msgs),
        "roles": role_counts,
        "tool_count": len(tools),
        "est_tokens": estimate_payload_tokens(body),
        "last_user_preview": bk.vault.redact_secrets(last_u[:400]),
    }
    if include_full_on_error:
        # Include redacted tail messages & tool names to diagnose HTTP 400/500 cleanly without blowing up log size
        tail_msgs = []
        for m in msgs[-4:]:
            if isinstance(m, dict):
                mc = dict(m)
                c = mc.get("content")
                if isinstance(c, str) and len(c) > 800:
                    mc["content"] = c[:800] + f"... [+{len(c) - 800} chars]"
                tail_msgs.append(mc)
        summary["tool_names"] = [
            str((t.get("function") or {}).get("name") or t.get("name") or "")
            for t in tools[:40] if isinstance(t, dict)
        ]
        summary["tail_messages"] = json.loads(bk.vault.redact_secrets(json.dumps(tail_msgs, ensure_ascii=False)))
        summary["non_message_params"] = {
            k: v for k, v in body.items() if k not in ("messages", "tools", "functions")
        }
    return summary


_ACTUAL_SECRET_VALUE_RE = re.compile(
    r"(?:"
    r"sk-[A-Za-z0-9_-]{16,}"
    r"|AIza[0-9A-Za-z_-]{25,}"
    r"|gh[pousr]_[A-Za-z0-9]{20,}"
    r"|-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"
    r"|(?i:\b(?:password|passwd|api[_-]?key|secret[_-]?key|access[_-]?token)\s*[:=]\s*['\"]?[^\s'\",;]{6,})"
    r"|(?i:\bBearer\s+[A-Za-z0-9._-]{16,})"
    r")"
)
_SYNTHETIC_SECRET_MARKER_RE = re.compile(
    r"(?i)(?:test|dummy|fake|mock|example|sample|placeholder|changeme|redacted|your[_-]?api[_-]?key|supersecret|hiddenpassword|xxxxx|000000)"
)
_REGEX_DEF_LINE_RE = re.compile(
    r"(?:re\.compile\s*\(|_RE\s*=|\[[A-Za-z0-9_\\-]+\]\{\d+,|\(\?:[^\)]*(?:AIza|sk-|ghp_))"
)
_SYNTHETIC_VAR_LINE_RE = re.compile(
    r"(?i)\b(?:fake|dummy|mock|sample|example|test|fixture)_(?:key|tok|token|secret|api_key|passwd|password)\s*="
)


def _classify_secret_match(raw: str) -> str:
    s = raw or ""
    if s.startswith("-----BEGIN "):
        return "private key"
    if s.startswith("sk-"):
        return "API key (sk-...)"
    if s.startswith("AIza"):
        return "Google API key"
    if s.startswith(("ghp_", "gho_", "ghu_", "ghs_", "ghr_")):
        return "GitHub token"
    if s.lower().startswith("bearer "):
        return "Bearer token"
    return "credential assignment"


def _is_synthetic_secret_context(text: str, start: int, end: int, val: str) -> bool:
    """Return True if match is a regex definition or synthetic unit-test fixture (never skips PEM keys)."""
    if val.startswith("-----BEGIN "):
        return False
    if _SYNTHETIC_SECRET_MARKER_RE.search(val):
        return True
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    line = text[line_start:(line_end if line_end >= 0 else len(text))]
    if _REGEX_DEF_LINE_RE.search(line) or _SYNTHETIC_VAR_LINE_RE.search(line):
        return True
    return False


def _find_real_secret_matches(text: str) -> list[str]:
    """Return genuine secret matches, ignoring regex definitions and synthetic unit-test fixtures (never skips PEM keys)."""
    if not text:
        return []
    hits: list[str] = []
    for m in _ACTUAL_SECRET_VALUE_RE.finditer(text):
        val = m.group(0)
        if _is_synthetic_secret_context(text, m.start(), m.end(), val):
            continue
        hits.append(val)
    return hits


def detect_payload_sensitivity(last_user: str, non_tool_text: str, tool_text: str = "") -> tuple[str, str]:
    """Classify payload sensitivity: ('strict', detail) for user/chat secrets, ('tool_only', detail) for tool output, or ('none', '')."""
    if bk._SENSITIVE_PROMPT_RE.search(last_user or ""):
        return "strict", "sensitive user prompt"
    chat_hits = _find_real_secret_matches(non_tool_text or "")
    if chat_hits:
        return "strict", f"secret in chat ({_classify_secret_match(chat_hits[0])})"
    tool_hits = _find_real_secret_matches(tool_text or "")
    if tool_hits:
        return "tool_only", f"secret in tool output ({_classify_secret_match(tool_hits[0])})"
    return "none", ""


def is_payload_sensitive(last_user: str, all_text: str) -> bool:
    """Block Cloud routing ONLY for explicit sensitive user prompts or real secret values (not docs or unit-test fixtures)."""
    level, _ = detect_payload_sensitivity(last_user, all_text, "")
    return level != "none"


def redact_tool_secrets_for_cloud(body: dict[str, Any]) -> dict[str, Any]:
    """Redact any real secret values inside role='tool' messages before forwarding a non-sensitive session to Cloud."""
    msgs = body.get("messages")
    if not isinstance(msgs, list):
        return body

    def _redact_str(s: str) -> str:
        def _rep(m: re.Match[str]) -> str:
            val = m.group(0)
            if _is_synthetic_secret_context(s, m.start(), m.end(), val):
                return val
            return "[REDACTED_SECRET]"

        return _ACTUAL_SECRET_VALUE_RE.sub(_rep, s)

    out_msgs = []
    changed = False
    for m in msgs:
        if not isinstance(m, dict) or m.get("role") != "tool":
            out_msgs.append(m)
            continue
        mc = dict(m)
        c = mc.get("content")
        if isinstance(c, str):
            rc = _redact_str(c)
            if rc != c:
                mc["content"] = rc
                changed = True
        elif isinstance(c, list):
            new_parts = []
            for p in c:
                if isinstance(p, dict) and isinstance(p.get("text"), str):
                    rt = _redact_str(p["text"])
                    if rt != p["text"]:
                        pc = dict(p)
                        pc["text"] = rt
                        new_parts.append(pc)
                        changed = True
                        continue
                new_parts.append(p)
            mc["content"] = new_parts
        out_msgs.append(mc)
    if not changed:
        return body
    out = dict(body)
    out["messages"] = out_msgs
    return out


def _trim_text_head_tail(text: str, max_chars: int, label: str = "earlier tool output") -> str:
    if len(text) <= max_chars:
        return text
    head_n = max(120, int(max_chars * 0.65))
    tail_n = max(80, max_chars - head_n)
    omitted = len(text) - head_n - tail_n
    return f"{text[:head_n]}\n... [auto-compacted {omitted:,} chars from {label} to fit context window] ...\n{text[-tail_n:]}"


def _msg_content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(p.get("text") or p.get("content") or "") for p in content if isinstance(p, dict))
    return ""


def _set_msg_text(msg: dict[str, Any], new_text: str) -> None:
    msg["content"] = [{"type": "text", "text": new_text}] if isinstance(msg.get("content"), list) else new_text


def _estimate_single_msg_tokens(msg: Any) -> int:
    try:
        raw = json.dumps(msg, ensure_ascii=False)
    except Exception:
        raw = str(msg)
    return max(12, int(len(raw) / 3.3) + 8)


def _compaction_anchor_key(msgs: list[Any], max_ctx_tokens: int) -> str:
    """Stable conversation key from system + first user message + context ceiling."""
    parts: list[str] = [str(int(max_ctx_tokens or 32768))]
    for m in msgs[:4]:
        if isinstance(m, dict) and m.get("role") in ("system", "developer", "user"):
            parts.append(f"{m.get('role')}:{_msg_content_to_text(m.get('content'))[:400]}")
            if m.get("role") == "user":
                break
    return hashlib.sha1("\n".join(parts).encode("utf-8", errors="ignore")).hexdigest()[:16]


def _fold_middle_messages(
    work: dict[str, Any],
    msgs: list[Any],
    max_ctx_tokens: int,
    target_tok: int,
    *,
    low_ratio: float = 0.52,
    min_tail_msgs: int = 14,
    archive_dir: Path | str | None = None,
    trigger_reason: str = "",
) -> tuple[int, int, dict[str, Any] | None, str]:
    """Chunk-fold oldest middle messages to ~low_ratio while archiving them to disk & preserving mode/edit digest."""
    head_end = 0
    while head_end < len(msgs) and isinstance(msgs[head_end], dict) and msgs[head_end].get("role") in ("system", "developer"):
        head_end += 1
    if head_end < len(msgs) and isinstance(msgs[head_end], dict) and msgs[head_end].get("role") == "user":
        head_end += 1
    if len(msgs) - head_end <= 4:
        return 0, head_end, None, ""

    low_target_tok = min(target_tok, max(2048, int(int(max_ctx_tokens or 32768) * float(low_ratio))))
    tools_tok = estimate_payload_tokens({"messages": [], "tools": work.get("tools") or work.get("functions") or []})
    head_tok = sum(_estimate_single_msg_tokens(m) for m in msgs[:head_end]) + 350
    tail_budget = max(1200, low_target_tok - tools_tok - head_tok)

    acc_tok, tail_start = 0, len(msgs)
    for i in range(len(msgs) - 1, head_end - 1, -1):
        mtok = _estimate_single_msg_tokens(msgs[i])
        if acc_tok + mtok > tail_budget and (len(msgs) - tail_start) >= min_tail_msgs:
            break
        acc_tok += mtok
        tail_start = i
    tail_start = align_tail_boundary(msgs, head_end, tail_start)
    if tail_start <= head_end:
        tail_start = align_tail_boundary(msgs, head_end, max(head_end + 1, len(msgs) - min_tail_msgs))

    folded, chosen_msg, arch_path, last_middle = 0, None, "", []
    while head_end < tail_start < len(msgs):
        middle = msgs[head_end:tail_start]
        last_middle = middle
        digest = extract_folded_digest(
            middle, msgs[:head_end],
            strip_thinking_fn=strip_thinking_from_text,
            redact_fn=bk.vault.redact_secrets,
        )
        fold_msg = {"role": "user", "content": digest}
        work["messages"] = msgs[:head_end] + [fold_msg] + msgs[tail_start:]
        folded, chosen_msg = len(middle), fold_msg
        if estimate_payload_tokens(work) <= target_tok:
            break
        nxt = tail_start + 1
        while nxt < len(msgs) - 2 and isinstance(msgs[nxt], dict) and msgs[nxt].get("role") == "tool":
            nxt += 1
        if nxt >= len(msgs) - 1 or nxt == tail_start:
            break
        tail_start = nxt
    if folded > 0 and last_middle and archive_dir:
        arch_path = archive_compacted_messages(
            last_middle, archive_dir, trigger_reason=trigger_reason, redact_fn=bk.vault.redact_secrets,
        )
        if arch_path:
            digest = extract_folded_digest(
                last_middle, msgs[:head_end],
                strip_thinking_fn=strip_thinking_from_text,
                redact_fn=bk.vault.redact_secrets,
                archive_path=arch_path,
            )
            chosen_msg = {"role": "user", "content": digest}
            work["messages"] = msgs[:head_end] + [chosen_msg] + msgs[tail_start:]
    return folded, tail_start, chosen_msg, arch_path


def trim_oversized_local_tool_outputs(
    body: dict[str, Any],
    max_ctx_tokens: int,
    *,
    is_cloud: bool = False,
) -> tuple[dict[str, Any], int]:
    """Cap individual giant role=='tool' payloads on Local/LAN slots (e.g. read_files without end_line)."""
    if is_cloud or not isinstance(body, dict):
        return body, 0
    raw_msgs = body.get("messages")
    if not isinstance(raw_msgs, list) or not raw_msgs:
        return body, 0
    slot_ctx = max(8192, int(max_ctx_tokens or 32768))
    per_tool_cap = max(32000, min(64000, int(slot_ctx * 1.1)))
    trimmed = 0
    new_msgs: list[Any] = []
    for m in raw_msgs:
        if isinstance(m, dict) and m.get("role") == "tool":
            txt = _msg_content_to_text(m.get("content"))
            if len(txt) > per_tool_cap:
                m_copy = dict(m)
                _set_msg_text(
                    m_copy,
                    _trim_text_head_tail(
                        txt,
                        per_tool_cap,
                        "oversized tool output — call read_files with explicit start_line and end_line",
                    ),
                )
                new_msgs.append(m_copy)
                trimmed += 1
                continue
        new_msgs.append(m)
    return (dict(body, messages=new_msgs), trimmed) if trimmed else (body, 0)


def _list_other_online_slots(
    exclude_nums: set[int],
    all_slots: list[dict[str, Any]],
    states: dict[int, tuple[str, str]],
) -> list[str]:
    return [
        f"LLM {int(s['slot'])} ({s.get('name', '')} / {s.get('model', '')})"
        for s in sorted(all_slots, key=lambda x: int(x.get("slot") or 0))
        if int(s.get("slot") or 0) not in exclude_nums
        and s.get("enabled", 1)
        and (s.get("model") or "").strip()
        and (states.get(int(s["slot"])) or ("green", ""))[0] == "green"
    ]


def _format_manual_slot_unavailable_message(
    pinned_slots: list[dict[str, Any]],
    states: dict[int, tuple[str, str]],
    reason: str,
    all_slots: list[dict[str, Any]],
) -> str:
    """Build an informative message when Auto Select is OFF and the selected LLM cannot run."""
    other_online = _list_other_online_slots({int(p.get("slot") or 0) for p in pinned_slots}, all_slots, states)
    other_note = f"\n\nOther online LLMs currently available: {', '.join(other_online)}." if other_online else ""
    if not pinned_slots:
        return (
            "[Auto Select is OFF] No LLM Server / Model is currently selected.\n\n"
            "Auto Select is disabled, so AI Primer Agent will not automatically switch to another LLM.\n\n"
            "Options to continue:\n"
            "- Select an online LLM in the Active Project LLM dropdown, OR\n"
            "- Enable 'Auto Select' to route automatically across online LLMs."
            + other_note
        )
    s0 = pinned_slots[0]
    snum, sname = int(s0.get("slot") or 0), str(s0.get("name") or f"LLM {s0.get('slot', '')}")
    smodel = str(s0.get("model") or "").strip() or "(no model configured)"
    st_col, st_msg = states.get(snum) or ("green", "")
    if not s0.get("enabled", 1):
        detail = f"LLM {snum} ({sname} / {smodel}) is currently disabled."
    elif not (s0.get("model") or "").strip():
        detail = f"LLM {snum} ({sname}) has no model configured."
    elif st_col == "amber":
        detail = f"LLM {snum} ({sname} / {smodel}) is not ready yet ({st_msg or 'Loading / Warning'})."
    elif st_col == "red":
        detail = f"LLM {snum} ({sname} / {smodel}) is currently offline ({st_msg or 'Server unreachable'})."
    else:
        detail = reason or f"LLM {snum} ({sname} / {smodel}) cannot handle this request as configured."
    return (
        f"[Auto Select is OFF] Selected LLM {snum}: {sname} ({smodel}) could not process this request.\n"
        f"Reason: {detail}\n\n"
        "Auto Select is disabled, so AI Primer Agent did not automatically switch to another LLM.\n\n"
        "Options to continue:\n"
        f"- Start, enable, or wait for LLM {snum} ({sname}) to become ready,\n"
        "- Click 'Clear Cline' to reduce context or adjust Context Window in LLM 'Setup',\n"
        "- Manually select another online LLM in the Active Project dropdown, OR\n"
        "- Enable 'Auto Select' if you want automatic switching across available LLMs."
        + other_note
    )


def _format_manual_slot_failure_message(
    slot: dict[str, Any],
    error_detail: str,
    all_slots: list[dict[str, Any]],
    states: dict[int, tuple[str, str]],
) -> str:
    """Build an informative runtime-failure message when Auto Select is OFF (never switches LLM)."""
    snum, sname = int(slot.get("slot") or 0), str(slot.get("name") or f"LLM {slot.get('slot', '')}")
    smodel = str(slot.get("model") or "").strip() or "(unknown model)"
    clean_err = re.sub(r"\s+", " ", str(error_detail or "Unknown upstream error")).strip()[:260]
    other_online = _list_other_online_slots({snum}, all_slots, states)
    other_note = f"\n\nOther online LLMs currently available: {', '.join(other_online)}." if other_online else ""
    return (
        f"[Auto Select is OFF] Selected LLM {snum}: {sname} ({smodel}) failed to complete this request.\n"
        f"Error: {clean_err}\n\n"
        "Auto Select is disabled, so AI Primer Agent did not automatically switch to another LLM.\n\n"
        "Options to continue:\n"
        f"- Verify {sname} is healthy/not overloaded and retry,\n"
        "- Click 'Clear Cline' to shrink context or adjust Context Window / model in LLM 'Setup',\n"
        "- Manually select another online LLM in the Active Project dropdown, OR\n"
        "- Enable 'Auto Select' to allow automatic failover."
        + other_note
    )


def compact_payload_for_context(
    body: dict[str, Any],
    max_ctx_tokens: int,
    *,
    target_ratio: float = 0.80,
    low_ratio: float = 0.52,
    anchor_cache: dict[str, dict[str, Any]] | None = None,
    anchor_key: str = "",
    archive_dir: Path | str | None = None,
    trigger_reason: str = "",
    min_tail_msgs: int = 14,
    bypass_anchor: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Chunk-compact & archive an oversized OpenAI chat payload with sticky KV-cache prefix reuse & mode/edit preservation."""
    before_tok = estimate_payload_tokens(body)
    target_tok = max(2048, int(int(max_ctx_tokens or 32768) * float(target_ratio)))
    raw_msgs = body.get("messages")
    if not isinstance(raw_msgs, list) or len(raw_msgs) <= 1:
        return body, {"compacted": False, "before_tokens": before_tok, "after_tokens": before_tok, "summary": "", "archive_path": ""}

    key = anchor_key or _compaction_anchor_key(raw_msgs, max_ctx_tokens)
    if (not bypass_anchor) and anchor_cache is not None and key in anchor_cache:
        anc = anchor_cache[key]
        he, fe, fmsg = int(anc.get("head_end") or 0), int(anc.get("fold_end") or 0), anc.get("fold_msg")
        if 0 < he < fe < len(raw_msgs) and isinstance(fmsg, dict):
            reused_msgs = (
                [dict(m) if isinstance(m, dict) else m for m in raw_msgs[:he]]
                + [dict(fmsg)]
                + [dict(m) if isinstance(m, dict) else m for m in raw_msgs[fe:]]
            )
            reused_work = dict(body, messages=reused_msgs)
            reused_tok = estimate_payload_tokens(reused_work)
            if reused_tok <= target_tok:
                return reused_work, {
                    "compacted": reused_tok < before_tok,
                    "reused_anchor": True,
                    "fold_end": fe,
                    "before_tokens": before_tok,
                    "after_tokens": reused_tok,
                    "trimmed_tools": 0,
                    "folded_turns": fe - he,
                    "archive_path": str(anc.get("archive_path") or ""),
                    "summary": f"Reused KV-cached compaction anchor: ~{before_tok:,} → ~{reused_tok:,} tok (prefix locked at msg {fe})",
                }

    if before_tok <= target_tok:
        return body, {"compacted": False, "before_tokens": before_tok, "after_tokens": before_tok, "summary": "", "archive_path": ""}

    msgs = [dict(m) if isinstance(m, dict) else m for m in raw_msgs]
    work = dict(body, messages=msgs)
    trimmed, stripped, folded, fold_end = 0, 0, 0, 0
    fold_msg: dict[str, Any] | None = None
    arch_path = ""
    deduped = deduplicate_superseded_tool_reads(msgs)

    # Proactive archive triggers (cold_resume / mode_switch / watermark) fold & archive the original untrimmed
    # middle slice first so full history is preserved on disk and the KV-cache prefix anchor locks immediately.
    if trigger_reason in ("cold_resume", "mode_switch", "watermark") and len(msgs) > max(8, int(min_tail_msgs)):
        folded, fold_end, fold_msg, arch_path = _fold_middle_messages(
            work, msgs, max_ctx_tokens, target_tok, low_ratio=low_ratio,
            min_tail_msgs=min_tail_msgs, archive_dir=archive_dir, trigger_reason=trigger_reason,
        )

    tool_idxs = [i for i, m in enumerate(work["messages"]) if isinstance(m, dict) and m.get("role") == "tool"]
    protected = set(tool_idxs[-4:])
    for cap in (2400, 1000):
        if estimate_payload_tokens(work) <= target_tok:
            break
        for i in tool_idxs:
            if i not in protected:
                txt = _msg_content_to_text(work["messages"][i].get("content"))
                if len(txt) > cap:
                    _set_msg_text(work["messages"][i], _trim_text_head_tail(txt, cap, "earlier tool output"))
                    trimmed += 1

    if estimate_payload_tokens(work) > target_tok:
        for i in range(max(0, len(work["messages"]) - 4)):
            m = work["messages"][i]
            if isinstance(m, dict) and m.get("role") == "assistant":
                for rk in ("reasoning_content", "reasoning", "thought"):
                    if rk in m:
                        m.pop(rk, None)
                        stripped += 1
                txt = _msg_content_to_text(m.get("content"))
                cleaned = strip_thinking_from_text(txt)
                if cleaned != txt:
                    _set_msg_text(m, cleaned)
                    stripped += 1

    if folded == 0 and estimate_payload_tokens(work) > target_tok and len(msgs) > 8:
        folded, fold_end, fold_msg, arch_path = _fold_middle_messages(
            work, msgs, max_ctx_tokens, target_tok, low_ratio=low_ratio,
            min_tail_msgs=min_tail_msgs, archive_dir=archive_dir, trigger_reason=trigger_reason,
        )

    if estimate_payload_tokens(work) > target_tok:
        for cap in (4000, 1800, 900):
            if estimate_payload_tokens(work) <= target_tok:
                break
            for m in work["messages"]:
                if isinstance(m, dict) and m.get("role") not in ("system", "developer"):
                    txt = _msg_content_to_text(m.get("content"))
                    if len(txt) > cap:
                        _set_msg_text(m, _trim_text_head_tail(txt, cap, f"{m.get('role')} message"))
                        trimmed += 1

    if anchor_cache is not None and folded > 0 and fold_msg is not None and fold_end > 0:
        he = 0
        while he < len(raw_msgs) and isinstance(raw_msgs[he], dict) and raw_msgs[he].get("role") in ("system", "developer"):
            he += 1
        if he < len(raw_msgs) and isinstance(raw_msgs[he], dict) and raw_msgs[he].get("role") == "user":
            he += 1
        if len(anchor_cache) >= 16:
            anchor_cache.pop(next(iter(anchor_cache)))
        anchor_cache[key] = {"head_end": he, "fold_end": fold_end, "fold_msg": dict(fold_msg), "archive_path": arch_path}

    after_tok = estimate_payload_tokens(work)
    parts = [p for p in (
        f"deduped {deduped} read(s)" if deduped else "",
        f"trimmed {trimmed} tool output(s)" if trimmed else "",
        f"stripped {stripped} reasoning block(s)" if stripped else "",
        f"archived {folded} older message(s)" if (folded and arch_path) else (f"folded {folded} older message(s)" if folded else ""),
    ) if p]
    arch_note = f" → {Path(arch_path).name}" if arch_path else ""
    summary = f"Auto-compacted context: ~{before_tok:,} → ~{after_tok:,} tok" + (f" ({', '.join(parts)}{arch_note})" if parts else "")
    return work, {
        "compacted": after_tok < before_tok, "reused_anchor": False, "fold_end": fold_end,
        "before_tokens": before_tok, "after_tokens": after_tok, "deduped_reads": deduped,
        "trimmed_tools": trimmed, "folded_turns": folded, "archive_path": arch_path, "summary": summary,
    }


def _describe_primary_server_hint(slots: list[dict[str, Any]] | None) -> tuple[str, bool]:
    """Return (friendly_server_name, has_managed_localllm) without assuming non-LocalLLM servers are LocalLLM."""

    ordered = sorted((slots or []), key=lambda x: int(x.get("slot") or 99))
    for s in ordered:
        try:
            if is_portable_llm_slot(s):
                return "LocalLLM", True
        except Exception:
            pass
    for s in ordered:
        nm = str(s.get("name") or "").strip()
        if nm:
            return nm, False
    return "your LLM server", False


def build_failover_ladder(
    body: dict[str, Any],
    slots: list[dict[str, Any]],
    slot_states: dict[int, tuple[str, str]],
    *,
    cooldown_until: dict[int, float] | None = None,
    live_ctx_map: dict[int, int] | None = None,
) -> tuple[list[dict[str, Any]], str, int, bool]:
    """Compute ordered failover list of eligible slots + human reason + est_tokens + is_sensitive."""
    now = time.monotonic()
    cd = cooldown_until or {}
    est_tokens = estimate_payload_tokens(body)
    last_user, non_tool_text, tool_text = _extract_message_texts(body)
    sens_level, sens_detail = detect_payload_sensitivity(last_user, non_tool_text, tool_text)
    override = _detect_inline_override(last_user)

    enabled = [
        s for s in sorted(slots, key=lambda x: int(x.get("slot") or 0))
        if s.get("enabled", 1) and (s.get("model") or "").strip()
    ]
    if not enabled:
        return [], "No enabled LLM slots configured.", est_tokens, (sens_level != "none")

    def _is_known_offline(s: dict[str, Any]) -> bool:
        st = slot_states.get(int(s["slot"]))
        return st is not None and st[0] in ("red", "amber")

    def _is_healthy(s: dict[str, Any]) -> bool:
        sn = int(s["slot"])
        if cd.get(sn, 0.0) > now:
            return False
        return not _is_known_offline(s)

    def _slot_ctx(s: dict[str, Any]) -> int:
        return int(bk._effective_slot_context(s, live_ctx_map) or 32768)

    online_enabled = [s for s in enabled if not _is_known_offline(s)]
    if not online_enabled:
        srv_lbl, _has_pllm = _describe_primary_server_hint(slots)
        return (
            [],
            f"No active (online) LLM servers/models are currently available. Start {srv_lbl} or enable an online LLM server in Active Project.",
            est_tokens,
            (sens_level != "none"),
        )
    eligible = [s for s in online_enabled if _is_healthy(s)]
    if not eligible:
        eligible = [s for s in online_enabled if cd.get(int(s["slot"]), 0.0) <= now] or list(online_enabled)

    redact_cloud_tools = False
    is_sensitive = sens_level == "strict"
    if sens_level == "strict":
        eligible = [s for s in eligible if (s.get("tier") or "Local") != "Cloud"]
        if not eligible:
            return [], f"Blocked: {sens_detail} cannot auto-route to Cloud while Local/LAN LLMs are unavailable.", est_tokens, True
    elif sens_level == "tool_only":
        local_lan = [s for s in eligible if (s.get("tier") or "Local") != "Cloud"]
        fitting_local = [s for s in local_lan if int(_slot_ctx(s) * 0.92) >= est_tokens]
        if fitting_local:
            eligible = local_lan
            is_sensitive = True
        else:
            cloud_fit = [
                s for s in eligible
                if (s.get("tier") or "Local") == "Cloud" and int(_slot_ctx(s) * 0.92) >= est_tokens
            ]
            if cloud_fit:
                redact_cloud_tools = True
                is_sensitive = False
            else:
                eligible = local_lan or eligible
                is_sensitive = True

    fitting = [s for s in eligible if int(_slot_ctx(s) * 0.92) >= est_tokens]
    if not fitting:
        max_ctx = max((_slot_ctx(s) for s in eligible), default=32768)
        if est_tokens > int(max_ctx * (1.0 if is_sensitive else 1.05)):
            if is_sensitive:
                return (
                    [],
                    f"Blocked: {sens_detail} cannot route to Cloud, and prompt (~{est_tokens:,} tok) exceeds all Local/LAN context windows (max {max_ctx:,} tok). Click 'Clear Cline' or increase Local/LAN context_window.",
                    est_tokens,
                    True,
                )
            return (
                [],
                f"Prompt (~{est_tokens:,} tok) exceeds the maximum context window of all available LLMs ({max_ctx:,} tok). Click 'Clear Cline' or enable a larger-context LLM.",
                est_tokens,
                False,
            )

    ctx_escalated = bool(fitting) and (len(fitting) < len(eligible))
    pool = fitting if fitting else eligible
    pool_ids = {int(s["slot"]) for s in pool}
    if ctx_escalated:
        fallback_tail = [
            s for s in eligible
            if int(s["slot"]) not in pool_ids and _slot_ctx(s) >= est_tokens
        ]
    else:
        fallback_tail = [s for s in eligible if int(s["slot"]) not in pool_ids]
    ctx_note = f" (context ~{est_tokens:,} tok)" if ctx_escalated else ""
    redact_note = " [tool secrets redacted]" if redact_cloud_tools else ""

    by_tier: dict[str, list[dict[str, Any]]] = {"Local": [], "LAN": [], "Cloud": []}
    for s in pool:
        t = s.get("tier") if s.get("tier") in by_tier else "Local"
        by_tier[t].append(s)

    if override:
        if override.startswith("llm"):
            want = int(override[-1])
            hit = [s for s in pool if int(s["slot"]) == want]
            if hit:
                rest = [s for s in pool if int(s["slot"]) != want] + fallback_tail
                return hit + rest, f"override @{override}{ctx_note}{redact_note}", est_tokens, is_sensitive
        else:
            tier_map = {"local": ("Local", "LAN", "Cloud"), "lan": ("LAN", "Local", "Cloud"), "cloud": ("Cloud", "LAN", "Local")}
            pref = tier_map.get(override, ("Local", "LAN", "Cloud"))
            ordered = [s for t in pref for s in by_tier[t]] + fallback_tail
            if ordered:
                return ordered, f"override @{override}{ctx_note}{redact_note}", est_tokens, is_sensitive

    if is_sensitive:
        ordered = by_tier["Local"] + by_tier["LAN"] + [s for s in fallback_tail if (s.get("tier") or "Local") != "Cloud"]
        return ordered, f"{sens_detail or 'sensitive prompt'} kept private{ctx_note}", est_tokens, True

    n = len(last_user)
    tool_turns = sum(1 for m in (body.get("messages") or []) if isinstance(m, dict) and m.get("role") == "tool")
    # KV-cache sticky Local-first routing: stay on fast Local GPU across multi-tool turns to reuse KV cache;
    # escalate to LAN/Cloud automatically when context exceeds Local's window, Local errors, or prompt is massive/explicitly tagged.
    if n >= 24000:
        pref = ("Cloud", "LAN", "Local")
        why = "large-prompt cloud task"
    elif ctx_escalated and not by_tier["Local"]:
        pref = ("LAN", "Cloud", "Local")
        why = "context-escalated task"
    elif by_tier["Local"]:
        pref = ("Local", "LAN", "Cloud")
        why = "sticky local KV-cache task" if tool_turns >= 1 else "fast local task"
    else:
        pref = ("LAN", "Cloud", "Local")
        why = "available server task"

    ordered = ([s for t in pref for s in by_tier[t]] or list(pool)) + fallback_tail
    return ordered, f"{why}{ctx_note}{redact_note}", est_tokens, False


def _resolve_slot_upstream(
    slot: dict[str, Any],
    *,
    vault_path: Path | None = None,
    data_dir: Path | None = None,
) -> tuple[str, str, str]:
    """Return (base_url_without_trailing_slash, model_id, api_key) for an OpenAI-compatible or Gemini slot."""
    prov = (slot.get("provider") or "openai").strip().lower()
    model = (slot.get("model") or "").strip()
    snum = int(slot.get("slot") or 0)
    key = bk.get_llm_slot_api_key(snum, prov, vault_path=vault_path, server_name=str(slot.get("name") or ""))
    if not key:
        key = bk._cline_saved_api_key(prov, data_dir=data_dir)
    if prov == "gemini":
        try:
            rurl = bk.gr.ensure_relay()
            if rurl:
                return f"{rurl.rstrip('/')}/v1beta/openai", model, key
        except Exception:
            pass
        return "https://generativelanguage.googleapis.com/v1beta/openai", model, key
    base = (slot.get("base_url") or "").strip().rstrip("/")
    return base, model, key


def _forward_gemini_slot(
    slot: dict[str, Any],
    body: dict[str, Any],
    api_key: str,
    *,
    want_stream: bool,
    timeout: float,
) -> tuple[bool, int, str, bytes]:
    """Call Gemini via AV-safe bk._direct_chat_gemini() and format standard OpenAI JSON or SSE response."""
    model_id = (slot.get("model") or "").strip()
    msgs = body.get("messages") or []
    sys_parts = [str(m.get("content") or "") for m in msgs if isinstance(m, dict) and m.get("role") == "system"]
    chat_msgs = [
        {"role": str(m.get("role") or "user"), "content": (m.get("content") if isinstance(m.get("content"), str) else json.dumps(m.get("content") or ""))}
        for m in msgs if isinstance(m, dict) and m.get("role") != "system"
    ]
    max_tok = max(512, int(body.get("max_tokens") or 2048))
    ok, txt, meta = bk._direct_chat_gemini(model_id, chat_msgs, "\n".join(sys_parts), api_key, max_tok, timeout)
    if not ok:
        return False, 502, "application/json", json.dumps({"error": {"message": str(txt)}}).encode("utf-8")
    rid = f"chatcmpl-gem-{int(time.time())}"
    if want_stream:
        chunk = {
            "id": rid, "object": "chat.completion.chunk", "created": int(time.time()), "model": model_id,
            "choices": [{"index": 0, "delta": {"role": "assistant", "content": txt}, "finish_reason": None}],
        }
        end_chunk = {
            "id": rid, "object": "chat.completion.chunk", "created": int(time.time()), "model": model_id,
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
        }
        sse = f"data: {json.dumps(chunk, ensure_ascii=False)}\n\ndata: {json.dumps(end_chunk, ensure_ascii=False)}\n\ndata: [DONE]\n\n"
        return True, 200, "text/event-stream", sse.encode("utf-8")
    out = {
        "id": rid, "object": "chat.completion", "created": int(time.time()), "model": model_id,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": txt}, "finish_reason": "stop"}],
        "usage": (meta or {}).get("usage") or {},
    }
    return True, 200, "application/json", json.dumps(out, ensure_ascii=False).encode("utf-8")


def format_user_friendly_router_error(
    status: int,
    err_txt: str,
    *,
    slot_name: str = "",
    model_id: str = "",
    base_url: str = "",
    snum: int = 0,
) -> str:
    """Translate raw HTTP / LLM server JSON errors into calm, plain-English guidance for non-technical users."""
    sname = (slot_name or f"LLM {snum}" if snum else "the active AI server").strip()
    low = (err_txt or "").lower()
    ov = bk.parse_context_overflow_error(err_txt)
    if ov is not None or _CTX_OVERFLOW_STATUS_RE.search(err_txt or ""):
        req_tok = int(ov[0]) if (ov and ov[0]) else 0
        avail_tok = int(ov[1]) if (ov and ov[1]) else 0
        is_lmstudio = (":1234" in (base_url or "")) or ("lm studio" in sname.lower())
        if avail_tok and avail_tok <= 12288 and (is_lmstudio or (":11438" not in (base_url or ""))):
            return (
                f"The active AI server ({sname}) currently only has room for {avail_tok:,} tokens, "
                f"which is too small for Cline's tools ({req_tok:,} needed). "
                "Open LLM Setup to switch LLM 1 to the built-in Portable LocalLLM (32,768+ context), "
                "increase the Context Length setting in your local AI server to at least 32,768, "
                "or switch to Chat UI for quick questions."
            )
        if req_tok and avail_tok:
            return (
                f"This conversation has grown larger than {sname} can hold at once ({req_tok:,} vs {avail_tok:,} tokens). "
                "Click 'Clear Cline' above to save a summary and start fresh, or select an AI model with a larger context window."
            )
        return (
            f"This conversation exceeded {sname}'s memory limit. "
            "Click 'Clear Cline' above to archive this chat and continue fresh, or choose a larger AI model."
        )
    if status in (401, 403) or "api key" in low or "unauthorized" in low or "authentication" in low:
        return (
            f"Could not connect to {sname} because its API key is missing or not accepted. "
            "Open LLM Setup to enter or update your API key."
        )
    if status == 429 or "rate limit" in low or "quota" in low or "resource_exhausted" in low:
        return (
            f"{sname} is temporarily busy (rate or usage limit reached). "
            "Please wait a moment and try again, or choose another online AI model."
        )
    if status == 404 or "model not found" in low or "not loaded" in low:
        mdl_part = f" ('{model_id}')" if model_id else ""
        return (
            f"The selected AI model{mdl_part} is not currently loaded on {sname}. "
            f"Open LLM Setup to choose an available model or start {sname}."
        )
    if status >= 500 or "timed out" in low or "timeout" in low:
        return (
            f"{sname} had a temporary server hiccup (HTTP {status}). "
            "Please try sending your message again, or pick another online AI model."
        )
    return (
        f"{sname} could not complete that request right now. "
        "Please try again, click 'Clear Cline' to start a fresh chat, or check the active Logs\\cline_*.log for technical details."
    )


def _open_upstream_request(
    base_url: str,
    payload: dict[str, Any],
    api_key: str,
    *,
    timeout: float = 300.0,
    connect_timeout: float = 8.0,
) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
    """Open streaming-capable HTTP/HTTPS POST /chat/completions with fast connect fail-over & generous read timeout."""
    endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
    parsed = urllib.parse.urlparse(endpoint)
    host = parsed.hostname or "127.0.0.1"
    is_https = parsed.scheme.lower() == "https"
    port = parsed.port or (443 if is_https else 80)
    path = parsed.path or "/v1/chat/completions"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    conn: http.client.HTTPConnection = (
        http.client.HTTPSConnection(host, port, timeout=min(connect_timeout, timeout))
        if is_https
        else http.client.HTTPConnection(host, port, timeout=min(connect_timeout, timeout))
    )
    conn.connect()
    if conn.sock is not None:
        conn.sock.settimeout(timeout)
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream, application/json",
        "Content-Length": str(len(raw)),
    }
    if api_key and api_key.lower() != "none":
        headers["Authorization"] = f"Bearer {api_key}"
    conn.request("POST", path, body=raw, headers=headers)
    resp = conn.getresponse()
    return conn, resp


_PREFILL_LOG_RE = re.compile(
    r"prompt processing,\s*n_tokens\s*=\s*(\d+),\s*progress\s*=\s*([0-9.]+),\s*t\s*=\s*([0-9.]+)\s*s\s*/\s*([0-9.]+)\s*tokens per second"
)


def _read_local_prefill_progress(base_url: str, req_wall_start: float) -> dict[str, Any] | None:
    """Read the latest live llama-server.log prefill progress line for localhost LocalLLM without extra HTTP load."""
    if not bk.is_localhost_url(base_url or ""):
        return None
    try:
        log_p = bk.IDE_ROOT / "LocalLLM" / "llama-server.log"
        if not log_p.is_file():
            return None
        st = log_p.stat()
        if st.st_mtime < (req_wall_start - 1.0):
            return None
        with open(log_p, "rb") as fh:
            if st.st_size > 4096:
                fh.seek(-4096, 2)
            tail = fh.read().decode("utf-8", errors="ignore")
        matches = list(_PREFILL_LOG_RE.finditer(tail))
        if not matches:
            return None
        m = matches[-1]
        n_tok = int(m.group(1))
        prog = max(0.0, min(1.0, float(m.group(2))))
        el_s = max(0.1, float(m.group(3)))
        tps = max(0.1, float(m.group(4)))
        pct = max(1, min(99, int(round(prog * 100.0))))
        est_rem = max(1.0, el_s * ((1.0 - prog) / prog)) if 0.01 <= prog < 0.995 else 0.0
        return {"pct": pct, "n_tokens": n_tok, "tps": round(tps, 1), "elapsed_s": round(el_s, 1), "est_rem_s": round(est_rem, 1)}
    except Exception:
        return None


def _abort_http_conn(conn: http.client.HTTPConnection | None, resp: http.client.HTTPResponse | None = None) -> None:
    """Shutdown and close the raw socket so a blocked resp.readline() thread unblocks immediately on Windows."""
    socks = []
    if conn is not None and getattr(conn, "sock", None) is not None:
        socks.append(conn.sock)
    raw = getattr(getattr(resp, "fp", None), "raw", None)
    rsock = getattr(raw, "_sock", None)
    if rsock is not None and rsock not in socks:
        socks.append(rsock)
    for s in socks:
        try:
            s.shutdown(socket.SHUT_RDWR)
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


def _start_sse_line_reader(
    resp: http.client.HTTPResponse,
    conn: http.client.HTTPConnection | None,
    *,
    max_timeout: float,
) -> tuple[queue.Queue[tuple[str, Any]], threading.Event]:
    """Read resp.readline() on a daemon thread so keepalive polling never sets a short socket timeout (avoids SocketIO poisoning)."""
    if conn is not None and conn.sock is not None:
        try:
            conn.sock.settimeout(max(float(max_timeout), 10.0) + 10.0)
        except Exception:
            pass
    line_q: queue.Queue[tuple[str, Any]] = queue.Queue()
    stop_ev = threading.Event()

    def _reader() -> None:
        try:
            while not stop_ev.is_set():
                ln = resp.readline()
                line_q.put(("line", ln))
                if not ln:
                    break
        except Exception as ex:
            if not stop_ev.is_set():
                line_q.put(("err", ex))

    threading.Thread(target=_reader, daemon=True, name="auto-router-sse-reader").start()
    return line_q, stop_ev


class AutoRouterServer:
    """In-process loopback OpenAI-compatible proxy routing per request across LLM 1 -> LLM 2 -> LLM 3."""

    def __init__(
        self,
        slots_provider: Callable[[], list[dict[str, Any]]],
        states_provider: Callable[[], dict[int, tuple[str, str]]],
        *,
        vault_path: Path | None = None,
        data_dir: Path | None = None,
        on_route: Callable[[dict[str, Any]], None] | None = None,
        show_thinking_provider: Callable[[], bool] | None = None,
        selected_slots_provider: Callable[[], list[int] | None] | None = None,
        on_thinking_progress: Callable[[dict[str, Any]], None] | None = None,
        on_exchange: Callable[[dict[str, Any]], None] | None = None,
        local_ctx_expander: Callable[[dict[str, Any], int], tuple[bool, int, str]] | None = None,
        on_status: Callable[[str], None] | None = None,
        on_confirm_switch: Callable[[dict[str, Any]], bool] | None = None,
        is_auto_select_provider: Callable[[], bool] | None = None,
        on_confirm_loop_stop: Callable[[dict[str, Any]], bool] | None = None,
        cooldown_sec: float = _COOLDOWN_SEC,
        upstream_timeout: float = 300.0,
        model_load_timeout: float = 480.0,
        sse_keepalive_sec: float = 5.0,
        model_load_probe: Callable[[dict[str, Any], str, str], dict[str, Any]] | None = None,
        on_chat_ui_exit: Callable[[], None] | None = None,
        archive_dir_provider: Callable[[], Path | str | None] | None = None,
    ) -> None:
        self._slots_provider = slots_provider
        self._states_provider = states_provider
        self._vault_path = vault_path
        self._data_dir = data_dir
        self._on_route = on_route
        self._show_thinking_provider = show_thinking_provider
        self._selected_slots_provider = selected_slots_provider
        self._on_thinking_progress = on_thinking_progress
        self._on_exchange = on_exchange
        self._local_ctx_expander = local_ctx_expander
        self._on_status = on_status
        self._on_confirm_switch = on_confirm_switch
        self._is_auto_select_provider = is_auto_select_provider
        self._on_confirm_loop_stop = on_confirm_loop_stop
        self._cooldown_sec = float(cooldown_sec)
        self._upstream_timeout = float(upstream_timeout)
        self._model_load_timeout = float(model_load_timeout)
        self._sse_keepalive_sec = max(0.2, float(sse_keepalive_sec))
        self._model_load_probe = model_load_probe
        self._on_chat_ui_exit = on_chat_ui_exit
        self._archive_dir_provider = archive_dir_provider
        self._cooldown_until: dict[int, float] = {}
        self._think_ema_sec: dict[str, float] = {}
        self._thought_signatures: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._expand_lock = threading.Lock()
        self._confirm_lock = threading.Lock()
        self._ollama_ctx: dict[tuple[int, str], int] = {}
        self._ollama_max_cap: dict[tuple[int, str], int] = {}
        self._compaction_anchors: dict[str, dict[str, Any]] = {}
        self._session_state: dict[str, dict[str, Any]] = {}
        self._declined_switches: dict[tuple[str, int, int], str] = {}
        self._warm_lock = threading.Lock()
        self._warm_conn: http.client.HTTPConnection | None = None
        self._warm_gen: int = 0
        self._last_route: dict[str, Any] = {}
        self._httpd: _ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = 0

    def _emit_status(self, msg: str) -> None:
        cb = self._on_status
        if cb is not None and msg:
            try:
                cb(str(msg))
            except Exception:
                pass

    def _get_archive_dir(self) -> Path | None:
        fn = self._archive_dir_provider
        if fn is None:
            return None
        try:
            d = fn()
            return Path(d) if d else None
        except Exception:
            return None

    def _maybe_proactive_compact_for_slot(
        self,
        req_body: dict[str, Any],
        slot: dict[str, Any],
        *,
        is_cloud_slot: bool,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Proactively archive & prune stale context on Local/LAN slots at KV-cache-friendly boundaries."""
        msgs = req_body.get("messages")
        if is_cloud_slot or not isinstance(msgs, list) or len(msgs) <= 1:
            return req_body, {"compacted": False}
        snum = int(slot.get("slot") or 0)
        slot_ctx = max(8192, int(bk._effective_slot_context(slot) or 32768))
        est_tok = estimate_payload_tokens(req_body)
        watermark_thresh = int(slot_ctx * 0.72)
        if len(msgs) <= 8 and est_tok <= watermark_thresh:
            return req_body, {"compacted": False}
        trimmed_tools = 0
        before_trim_tok = est_tok
        if est_tok > watermark_thresh:
            req_body, trimmed_tools = trim_oversized_local_tool_outputs(req_body, slot_ctx, is_cloud=False)
            if trimmed_tools:
                est_tok = estimate_payload_tokens(req_body)
                msgs = req_body.get("messages") or msgs
        conv_key = _compaction_anchor_key(msgs, 0)
        anc_key = _compaction_anchor_key(msgs, slot_ctx)
        cur_mode = detect_latest_session_mode(msgs)
        with self._lock:
            prev = dict(self._session_state.get(conv_key) or {})
            has_anchor = anc_key in self._compaction_anchors
        prev_slot = int(prev.get("slot") or 0)
        prev_mode = str(prev.get("mode") or "")
        is_cold = (prev_slot != snum)
        mode_flipped = bool(prev_mode and cur_mode and cur_mode != prev_mode)
        cold_thresh = max(18000, int(slot_ctx * 0.45))

        trigger = ""
        target_ratio, low_ratio, bypass_anc, min_tail = 0.72, 0.45, False, 10
        if mode_flipped and est_tok > 20000 and len(msgs) > 8:
            trigger, target_ratio, low_ratio, bypass_anc, min_tail = "mode_switch", 0.48, 0.40, True, 8
        elif is_cold and est_tok > cold_thresh and len(msgs) > 8:
            trigger, target_ratio, low_ratio, bypass_anc, min_tail = "cold_resume", 0.45, 0.38, False, 8
        elif has_anchor or est_tok > watermark_thresh:
            trigger, target_ratio, low_ratio, bypass_anc, min_tail = "watermark", 0.72, 0.45, False, min(10, max(2, len(msgs) - 2))

        with self._lock:
            if len(self._session_state) >= 16 and conv_key not in self._session_state:
                self._session_state.pop(next(iter(self._session_state)))
            self._session_state[conv_key] = {"slot": snum, "mode": cur_mode or prev_mode}
        if not trigger:
            if trimmed_tools:
                summary = f"Trimmed {trimmed_tools} oversized tool output(s): ~{before_trim_tok:,} → ~{est_tok:,} tok"
                self._emit_status(summary)
                return req_body, {
                    "compacted": est_tok < before_trim_tok,
                    "reused_anchor": False,
                    "before_tokens": before_trim_tok,
                    "after_tokens": est_tok,
                    "trimmed_tools": trimmed_tools,
                    "summary": summary,
                }
            return req_body, {"compacted": False}
        arch_dir = self._get_archive_dir()
        with self._lock:
            out_b, cinfo = compact_payload_for_context(
                req_body, slot_ctx,
                target_ratio=target_ratio, low_ratio=low_ratio,
                anchor_cache=self._compaction_anchors, anchor_key=anc_key,
                archive_dir=arch_dir, trigger_reason=trigger,
                min_tail_msgs=min_tail, bypass_anchor=bypass_anc,
            )
        if trimmed_tools and not cinfo.get("compacted"):
            cinfo = dict(
                cinfo,
                compacted=est_tok < before_trim_tok,
                before_tokens=before_trim_tok,
                after_tokens=est_tok,
                trimmed_tools=trimmed_tools,
                summary=f"Trimmed {trimmed_tools} oversized tool output(s): ~{before_trim_tok:,} → ~{est_tok:,} tok",
            )
        if cinfo.get("compacted") and not cinfo.get("reused_anchor"):
            self._emit_status(cinfo["summary"])
        return out_b, cinfo

    def _is_auto_select_active(self, sel_nums: list[int] | None) -> bool:
        if self._is_auto_select_provider is not None:
            try:
                return bool(self._is_auto_select_provider())
            except Exception:
                pass
        return (sel_nums is None) or (len(sel_nums) != 1)

    @staticmethod
    def _build_switch_reason(
        cur_info: dict[str, Any],
        cand_slot: dict[str, Any],
        base_reason: str,
        *,
        fail_err: str = "",
        est_tokens: int = 0,
        from_ctx: int = 0,
        to_ctx: int = 0,
        cur_offline: bool = False,
    ) -> tuple[str, bool]:
        """Return (concise_explanation, is_mandatory) explaining why switching LLM Server/Model is necessary or recommended."""
        fn = str(cur_info.get("name") or f"LLM {cur_info.get('slot', '')}")
        fm = str(cur_info.get("model") or "")
        tn = str(cand_slot.get("name") or f"LLM {cand_slot.get('slot', '')}")
        tm = str(cand_slot.get("model") or "")
        if fail_err:
            short = re.sub(r"\s+", " ", fail_err).strip()[:160]
            return (f"{fn} ({fm}) failed ({short}). Switching to {tn} ({tm}) is necessary to complete this request.", True)
        if cur_offline:
            return (f"{fn} ({fm}) is currently offline or unavailable. Switching to {tn} ({tm}) is necessary to continue.", True)
        if from_ctx > 0 and est_tokens > int(from_ctx * 0.88):
            return (
                f"Current context (~{est_tokens:,} tokens) exceeds {fn}'s {from_ctx:,}-token window. "
                f"Switching to {tn} ({tm}, {to_ctx:,} ctx) is recommended so the full context fits.",
                False,
            )
        why = (base_reason or "Auto Select routing policy").strip().rstrip(".")
        return (f"Auto Select recommends switching from {fn} ({fm}) to {tn} ({tm}): {why}.", False)

    def _request_switch_approval(
        self,
        cur_info: dict[str, Any],
        cand_slot: dict[str, Any],
        why_text: str,
        *,
        est_tokens: int,
        from_ctx: int,
        to_ctx: int,
        is_mandatory: bool,
        cur_offline: bool = False,
    ) -> str:
        """Return normalized decision: 'switch' | 'stay' | 'compact' | 'new_session' | 'cancel'."""
        cb = self._on_confirm_switch
        if cb is None:
            return "switch"
        req = {
            "from_slot": int(cur_info.get("slot") or 0),
            "from_name": str(cur_info.get("name") or ""),
            "from_tier": str(cur_info.get("tier") or ""),
            "from_model": str(cur_info.get("model") or ""),
            "to_slot": int(cand_slot.get("slot") or 0),
            "to_name": str(cand_slot.get("name") or ""),
            "to_tier": str(cand_slot.get("tier") or ""),
            "to_model": str(cand_slot.get("model") or ""),
            "reason": why_text,
            "is_mandatory": bool(is_mandatory),
            "cur_offline": bool(cur_offline),
            "can_compact": (not cur_offline) and (from_ctx > 0) and (est_tokens > int(from_ctx * 0.70)),
            "est_tokens": int(est_tokens),
            "from_ctx": int(from_ctx),
            "to_ctx": int(to_ctx),
        }
        with self._confirm_lock:
            try:
                raw_ans = cb(req)
            except Exception:
                return "cancel" if is_mandatory else "stay"
        if isinstance(raw_ans, str):
            norm = raw_ans.strip().lower()
            if norm in ("switch", "yes", "approve", "true"):
                return "switch"
            if norm in ("compact", "new_session", "cancel", "stay"):
                return norm
        return "switch" if bool(raw_ans) else ("cancel" if is_mandatory else "stay")

    @staticmethod
    def _send_synthetic_chat_reply(
        handler: http.server.BaseHTTPRequestHandler,
        model_id: str,
        text: str,
        *,
        want_stream: bool,
        slot_num: int = 0,
    ) -> None:
        rid = f"chatcmpl-guard-{int(time.time())}"
        if want_stream:
            ch1 = {"id": rid, "object": "chat.completion.chunk", "created": int(time.time()), "model": model_id,
                   "choices": [{"index": 0, "delta": {"role": "assistant", "content": text}, "finish_reason": None}]}
            ch2 = {"id": rid, "object": "chat.completion.chunk", "created": int(time.time()), "model": model_id,
                   "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
            raw = f"data: {json.dumps(ch1, ensure_ascii=False)}\n\ndata: {json.dumps(ch2, ensure_ascii=False)}\n\ndata: [DONE]\n\n".encode("utf-8")
            ctype = "text/event-stream"
        else:
            doc = {"id": rid, "object": "chat.completion", "created": int(time.time()), "model": model_id,
                   "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}]}
            raw = json.dumps(doc, ensure_ascii=False).encode("utf-8")
            ctype = "application/json"
        handler.send_response(200)
        handler.send_header("Content-Type", ctype)
        handler.send_header("Content-Length", str(len(raw)))
        if slot_num:
            handler.send_header("X-Auto-Router-Slot", str(slot_num))
        handler.send_header("X-Auto-Router-Guard", "loop-breaker")
        handler.send_header("Connection", "close")
        handler.end_headers()
        handler.wfile.write(raw)

    @staticmethod
    def _write_sse_chunk(handler: http.server.BaseHTTPRequestHandler, obj: dict[str, Any]) -> None:
        handler.wfile.write(f"data: {json.dumps(obj, ensure_ascii=False)}\n\n".encode("utf-8"))
        handler.wfile.flush()

    @classmethod
    def _flush_sse_done(cls, handler: http.server.BaseHTTPRequestHandler, tfilter: _ThinkingStreamFilter, model_id: str) -> None:
        rem = tfilter.flush_content()
        if rem:
            cls._write_sse_chunk(handler, {"id": "chatcmpl-flush", "object": "chat.completion.chunk", "created": int(time.time()), "model": model_id, "choices": [{"index": 0, "delta": {"content": rem}, "finish_reason": None}]})
        handler.wfile.write(b"data: [DONE]\n\n")
        handler.wfile.flush()

    @staticmethod
    def _send_sse_headers(handler: http.server.BaseHTTPRequestHandler, status: int, snum: int, model_id: str) -> None:
        handler.send_response(status)
        handler.send_header("Content-Type", "text/event-stream")
        handler.send_header("Cache-Control", "no-cache")
        handler.send_header("X-Auto-Router-Slot", str(snum))
        handler.send_header("X-Auto-Router-Model", model_id)
        handler.send_header("Connection", "close")
        handler.end_headers()

    def _probe_slot_load_state(self, slot: dict[str, Any], model_id: str, api_key: str) -> dict[str, Any]:
        if self._model_load_probe is not None:
            try:
                res = self._model_load_probe(slot, model_id, api_key)
                if isinstance(res, dict):
                    return res
            except Exception:
                pass
        try:
            return bk.get_model_load_state(slot, model_id, api_key=api_key, timeout=1.5)
        except Exception:
            return {"online": False, "available": False, "state": "unknown", "backend": "unknown"}

    def _compute_slot_wait_budget(
        self, load_info: dict[str, Any], *, is_cloud: bool, has_backup: bool, est_tokens: int = 0,
    ) -> tuple[float, bool]:
        """Return (eff_timeout_sec, is_cold_load). Scales prefill budget for online Local/LAN servers up to upstream_timeout."""
        online = bool(load_info.get("online"))
        avail = bool(load_info.get("available"))
        state = str(load_info.get("state") or "unknown").lower()
        is_cold = (not is_cloud) and online and avail and state in ("unloaded", "loading")
        if is_cold:
            return max(self._upstream_timeout, self._model_load_timeout), True
        if has_backup:
            if (not is_cloud) and online and avail:
                tok_i = max(0, int(est_tokens or 0))
                if tok_i <= 4000:
                    return min(self._upstream_timeout, 120.0), False
                scaled = 120.0 + ((tok_i - 4000) / 4000.0) * 180.0
                return min(self._upstream_timeout, max(120.0, scaled)), False
            return min(self._upstream_timeout, 60.0), False
        return self._upstream_timeout, False

    def _open_upstream_with_keepalive(
        self,
        handler: http.server.BaseHTTPRequestHandler,
        open_fn: Callable[[], tuple[http.client.HTTPConnection, http.client.HTTPResponse]],
        *,
        want_stream: bool,
        sse_headers_sent: bool,
        snum: int,
        model_id: str,
        slot_name: str,
        is_cold_load: bool,
        allow_early_sse: bool,
        t_req_start: float,
        base_url: str = "",
        is_cloud_slot: bool = False,
        sse_sent_ref: list[bool] | None = None,
    ) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse, bool]:
        """Run blocking upstream open on a worker while flushing SSE keepalives & live prefill progress."""
        if sse_sent_ref is not None and sse_headers_sent:
            sse_sent_ref[0] = True
        if not (want_stream and (is_cold_load or allow_early_sse or sse_headers_sent)):
            conn, resp = open_fn()
            return conn, resp, sse_headers_sent
        box: dict[str, Any] = {}
        done_ev = threading.Event()
        req_wall_start = time.time()

        def _worker() -> None:
            try:
                box["res"] = open_fn()
            except Exception as ex:
                box["err"] = ex
            finally:
                done_ev.set()

        t_wait = time.monotonic()
        threading.Thread(target=_worker, daemon=True, name="auto-router-load-wait").start()
        if is_cold_load and not sse_headers_sent:
            self._send_sse_headers(handler, 200, snum, model_id)
            handler.wfile.write(b": loading model\n\n")
            handler.wfile.flush()
            sse_headers_sent = True
            if sse_sent_ref is not None:
                sse_sent_ref[0] = True
        last_ka, last_ui = time.monotonic(), t_wait
        ka_iv = self._sse_keepalive_sec
        early_hdr_delay = min(2.0, ka_iv)
        while not done_ev.wait(timeout=0.15):
            now = time.monotonic()
            if not sse_headers_sent and (now - t_wait >= early_hdr_delay):
                self._send_sse_headers(handler, 200, snum, model_id)
                handler.wfile.write(b": keepalive\n\n")
                handler.wfile.flush()
                sse_headers_sent = True
                if sse_sent_ref is not None:
                    sse_sent_ref[0] = True
                last_ka = now
            elif sse_headers_sent and (now - last_ka >= ka_iv):
                handler.wfile.write(b": loading model\n\n" if is_cold_load else b": keepalive\n\n")
                handler.wfile.flush()
                last_ka = now
            el_now = max(0.0, now - t_req_start)
            if is_cold_load and (now - last_ui >= 0.5):
                last_ui = now
                self._emit_thinking({
                    "phase": "loading", "model": model_id, "slot": snum,
                    "server": slot_name, "elapsed_s": el_now,
                })
            elif (not is_cold_load) and (not is_cloud_slot) and el_now >= 1.5 and (now - last_ui >= 0.75):
                last_ui = now
                pf = _read_local_prefill_progress(base_url, req_wall_start) if base_url else None
                if pf is not None:
                    self._emit_thinking({
                        "phase": "prefill", "model": model_id, "slot": snum,
                        "pct": pf["pct"], "n_tokens": pf["n_tokens"],
                        "tps": pf["tps"], "est_rem_s": pf["est_rem_s"], "elapsed_s": el_now,
                    })
                else:
                    self._emit_thinking({"phase": "prefill", "model": model_id, "slot": snum, "pct": 0, "elapsed_s": el_now})
        if "err" in box:
            raise box["err"]
        conn, resp = box["res"]
        return conn, resp, sse_headers_sent

    def _stream_upstream_to_client(
        self, handler: http.server.BaseHTTPRequestHandler, conn: http.client.HTTPConnection | None,
        resp: http.client.HTTPResponse, *, status: int, snum: int, model_id: str, prov: str,
        base_url: str, ema_key: str, est_think: float, t_req_start: float, hide_thinking: bool,
        is_cloud_slot: bool, use_ollama_native: bool, headers_already_sent: bool = False,
        first_token_timeout: float | None = None, is_cold_load: bool = False, slot_name: str = "",
    ) -> tuple[_ThinkingStreamFilter, StreamLoopGuard, http.client.HTTPConnection | None]:
        """Stream OpenAI SSE or Ollama NDJSON to client with live keepalives & thought-loop circuit breaking."""
        if not headers_already_sent:
            self._send_sse_headers(handler, status, snum, model_id)
        tfilter = _ThinkingStreamFilter(hide_thinking=hide_thinking)
        loop_guard = StreamLoopGuard(is_cloud=is_cloud_slot)
        sse_idx_to_id: dict[int, str] = {}
        oll_req_id, oll_tc_counter = f"chatcmpl-oll-{int(time.time())}", [0]
        last_emit, last_ka, recorded_think = t_req_start, time.monotonic(), False
        saw_any_chunk = False
        first_tok_budget = float(first_token_timeout if first_token_timeout is not None else self._upstream_timeout)
        last_data_t = time.monotonic()
        req_wall_start = time.time() - max(0.0, last_data_t - t_req_start)
        line_q, stop_reader = _start_sse_line_reader(
            resp, conn, max_timeout=max(first_tok_budget, self._upstream_timeout),
        )
        poll_iv = min(0.5, self._sse_keepalive_sec)
        while True:
            try:
                kind, item = line_q.get(timeout=poll_iv)
            except queue.Empty:
                now_t = time.monotonic()
                silent_s = now_t - last_data_t
                limit_s = first_tok_budget if not saw_any_chunk else self._upstream_timeout
                if silent_s >= limit_s:
                    stop_reader.set()
                    _abort_http_conn(conn, resp)
                    conn = None
                    raise TimeoutError(
                        f"Upstream silent for {int(silent_s)}s (budget={int(limit_s)}s, cold_load={is_cold_load})"
                    )
                if now_t - last_ka >= self._sse_keepalive_sec:
                    handler.wfile.write(b": loading model\n\n" if (is_cold_load and not saw_any_chunk) else b": keepalive\n\n")
                    handler.wfile.flush()
                    last_ka = now_t
                if (not saw_any_chunk) and (now_t - last_emit >= 0.75):
                    last_emit = now_t
                    el_now = max(0.0, now_t - t_req_start)
                    if is_cold_load:
                        self._emit_thinking({
                            "phase": "loading", "model": model_id, "slot": snum,
                            "server": slot_name, "elapsed_s": el_now,
                        })
                    elif (not is_cloud_slot) and el_now >= 1.5:
                        pf = _read_local_prefill_progress(base_url, req_wall_start)
                        if pf is not None:
                            self._emit_thinking({
                                "phase": "prefill", "model": model_id, "slot": snum,
                                "pct": pf["pct"], "n_tokens": pf["n_tokens"],
                                "tps": pf["tps"], "est_rem_s": pf["est_rem_s"], "elapsed_s": el_now,
                            })
                        else:
                            self._emit_thinking({
                                "phase": "prefill", "model": model_id, "slot": snum,
                                "pct": 0, "elapsed_s": el_now,
                            })
                continue
            if kind == "err":
                stop_reader.set()
                raise item
            raw_line = item
            if not raw_line:
                break
            now = time.monotonic()
            last_data_t = now
            if not saw_any_chunk:
                saw_any_chunk = True
                loop_guard.start_clock(now=now)
                if is_cold_load:
                    self._emit_thinking({"phase": "thinking", "model": model_id, "slot": snum, "elapsed_s": 0.0, "est_rem_s": est_think, "pct": 5})
            elapsed = max(0.0, now - t_req_start)
            stripped = raw_line.decode("utf-8", errors="replace").strip()
            if not stripped:
                continue
            is_oll_done = False
            if use_ollama_native:
                try:
                    oll_obj = json.loads(stripped)
                except Exception:
                    continue
                chunk_obj = ollama_chunk_to_openai_sse(oll_obj, model_id, oll_req_id, oll_tc_counter)
                is_oll_done = bool(oll_obj.get("done"))
            elif stripped.startswith("data:"):
                payload_s = stripped[5:].strip()
                if payload_s == "[DONE]":
                    self._flush_sse_done(handler, tfilter, model_id)
                    break
                try:
                    chunk_obj = json.loads(payload_s)
                except Exception:
                    handler.wfile.write(raw_line)
                    handler.wfile.flush()
                    continue
            else:
                handler.wfile.write(raw_line)
                handler.wfile.flush()
                continue

            if prov == "gemini" or "/v1beta/openai" in base_url.lower():
                _capture_thought_signatures(chunk_obj, self._thought_signatures, idx_to_id=sse_idx_to_id, lock=self._lock)
            raw_d = ((chunk_obj.get("choices") or [{}])[0].get("delta") or {}) if isinstance(chunk_obj.get("choices"), list) and chunk_obj["choices"] else {}
            tripped, trip_reason = loop_guard.feed(
                thinking=str(raw_d.get("reasoning_content") or raw_d.get("reasoning") or raw_d.get("thought") or ""),
                content=str(raw_d.get("content") or ""),
                has_tool_call=bool(raw_d.get("tool_calls") or raw_d.get("function_call")),
                now=now,
            )
            if tripped:
                should_stop = True
                cb_loop = self._on_confirm_loop_stop
                if cb_loop is not None:
                    with self._confirm_lock:
                        try:
                            should_stop = bool(cb_loop({
                                "slot": snum,
                                "model": model_id,
                                "reason": trip_reason,
                                "elapsed_s": int(elapsed),
                                "excerpt": bk.vault.redact_secrets(getattr(loop_guard, "excerpt", "") or "")[:180],
                            }))
                        except Exception:
                            should_stop = True
                if not should_stop:
                    loop_guard.snooze(now=time.monotonic())
                    self._emit_status(f"User chose to let LLM {snum} ({model_id}) continue thinking.")
                else:
                    stop_reader.set()
                    _abort_http_conn(conn, resp)
                    conn = None
                    stop_notice = f"\n\n[Auto-Router stopped generation after loop detection: {trip_reason}. Please redirect or clarify.]"
                    self._emit_status(f"Loop breaker stopped LLM {snum}: {trip_reason}")
                    self._write_sse_chunk(handler, {"id": "chatcmpl-loopstop", "object": "chat.completion.chunk", "created": int(time.time()), "model": model_id, "choices": [{"index": 0, "delta": {"content": stop_notice}, "finish_reason": "stop"}]})
                    handler.wfile.write(b"data: [DONE]\n\n")
                    handler.wfile.flush()
                    break

            filtered_obj, is_think = tfilter.process_sse_data_json(chunk_obj)
            if tfilter.saw_content and not recorded_think:
                recorded_think = True
                if tfilter.saw_reasoning or elapsed >= 1.2:
                    self._record_think_duration(ema_key, elapsed)
                self._emit_thinking({"phase": "responding", "model": model_id, "slot": snum, "elapsed_s": elapsed, "est_rem_s": 0.0, "pct": 100})
            elif (is_think or not tfilter.saw_content) and (now - last_emit >= 0.35):
                last_emit = now
                pct = min(95, max(5, int(round((elapsed / max(2.0, est_think)) * 100.0))))
                rem_s = max(1.0, est_think - elapsed) if elapsed < est_think else max(1.0, elapsed * 0.25)
                self._emit_thinking({"phase": "thinking", "model": model_id, "slot": snum, "elapsed_s": elapsed, "est_rem_s": rem_s, "pct": pct})
            if filtered_obj is not None:
                self._write_sse_chunk(handler, filtered_obj)
                last_ka = now
            elif now - last_ka >= 1.0:
                handler.wfile.write(b": keepalive\n\n")
                handler.wfile.flush()
                last_ka = now
            if is_oll_done:
                self._flush_sse_done(handler, tfilter, model_id)
                break
        stop_reader.set()
        _abort_http_conn(conn, resp)
        conn = None
        return tfilter, loop_guard, conn

    def _emit_thinking(self, info: dict[str, Any]) -> None:
        cb = self._on_thinking_progress
        if cb is not None:
            try:
                cb(info)
            except Exception:
                pass

    def _emit_exchange(self, record: dict[str, Any]) -> None:
        cb = self._on_exchange
        if cb is not None:
            try:
                cb(record)
            except Exception:
                pass

    def _should_show_thinking(self) -> bool:
        fn = self._show_thinking_provider
        if fn is None:
            return True
        try:
            return bool(fn())
        except Exception:
            return True

    def _get_est_think_sec(self, key: str) -> float:
        with self._lock:
            return float(self._think_ema_sec.get(key, 12.0))

    def _record_think_duration(self, key: str, duration_s: float) -> None:
        d = max(2.0, min(180.0, float(duration_s)))
        with self._lock:
            prev = self._think_ema_sec.get(key)
            self._think_ema_sec[key] = (0.65 * prev + 0.35 * d) if prev is not None else d

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1" if self.port else ""

    @property
    def is_running(self) -> bool:
        return self._httpd is not None and self.port > 0

    @property
    def last_route(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._last_route)

    def reset_cooldowns(self) -> None:
        with self._lock:
            self._cooldown_until.clear()
            self._declined_switches.clear()

    def mark_slot_failed(self, slot_num: int) -> None:
        with self._lock:
            self._cooldown_until[int(slot_num)] = time.monotonic() + self._cooldown_sec

    def start(self) -> str:
        if self.is_running:
            return self.base_url
        router = self

        class _Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_a):
                return

            def _send_json(self, code: int, obj: dict[str, Any]) -> None:
                raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:
                p = self.path.split("?", 1)[0].rstrip("/")
                if p.endswith("/health"):
                    self._send_json(200, {"status": "ok", "model": AUTO_ROUTER_MODEL_ID, "last_route": router.last_route})
                elif p.endswith("/models"):
                    self._send_json(200, {
                        "object": "list",
                        "data": [{"id": AUTO_ROUTER_MODEL_ID, "object": "model", "owned_by": "ai-agent-assistant"}],
                    })
                else:
                    self._send_json(404, {"error": {"message": f"Unknown path: {self.path}"}})

            def do_POST(self) -> None:
                p = self.path.split("?", 1)[0].rstrip("/")
                if not p.endswith("/chat/completions"):
                    self._send_json(404, {"error": {"message": f"Unsupported endpoint: {self.path}"}})
                    return
                try:
                    n = int(self.headers.get("Content-Length") or "0")
                    raw = self.rfile.read(n) if n > 0 else b"{}"
                    body = json.loads(raw.decode("utf-8", errors="replace"))
                except Exception as ex:
                    self._send_json(400, {"error": {"message": f"Invalid JSON request: {ex}"}})
                    return
                router._handle_chat(self, body)

        self._httpd = _ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = int(self._httpd.server_address[1])
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self.base_url

    def cancel_prewarm(self) -> None:
        """Immediately abort any in-flight background KV-cache pre-warm so real user prompts never wait."""
        with self._warm_lock:
            self._warm_gen += 1
            conn = self._warm_conn
            self._warm_conn = None
        if conn is not None:
            _abort_http_conn(conn)

    def prewarm_local_context(
        self,
        slot: dict[str, Any],
        messages_path: str | Path | None,
        cache_dir: str | Path | None,
        *,
        mode: str = "plan",
        max_tokens_budget: int = 1200,
        timeout_sec: float = 18.0,
    ) -> bool:
        """Fast speculative LocalLLM warm-up (keeps model weights hot in ~1-5s; never grinds 3+ mins on startup)."""
        if not isinstance(slot, dict) or (slot.get("tier") or "Local") != "Local":
            return False
        base_url = str(slot.get("base_url") or "").strip().rstrip("/")
        model_id = str(slot.get("model") or "").strip()
        snum = int(slot.get("slot") or 1)
        srv_name = "LocalLLM" if is_portable_llm_slot(slot) else (str(slot.get("name") or "").strip() or "Local LLM")
        if not base_url or not model_id or not bk.is_localhost_url(base_url):
            return False
        snap = load_kv_prefix_snapshot(cache_dir, mode=mode)
        sys_msg = snap.get("system") if isinstance(snap, dict) else None
        tools = snap.get("tools") if isinstance(snap, dict) else []
        msgs = build_prewarm_openai_messages(messages_path, sys_msg)
        if not msgs:
            msgs = [{"role": "user", "content": "Ready."}]
        elif msgs[-1].get("role") != "user":
            msgs.append({"role": "user", "content": "Ready."})

        # Keep startup warm-up fast (<~5s): if full history/tools exceed budget, trim to compact model-hot warm-up
        budget = max(256, int(max_tokens_budget or 1200))
        payload: dict[str, Any] = {
            "model": model_id,
            "messages": msgs,
            "max_tokens": 1,
            "stream": False,
            "cache_prompt": True,
        }
        if tools:
            payload["tools"] = tools
        est_tok = estimate_payload_tokens(payload)
        if est_tok > budget:
            # Try compact system-only prefix first (without multi-turn history or large tool schemas)
            sys_only = [m for m in msgs if m.get("role") == "system"][:1]
            cand_msgs = sys_only + [{"role": "user", "content": "Ready."}]
            cand_payload: dict[str, Any] = {
                "model": model_id, "messages": cand_msgs, "max_tokens": 1, "stream": False, "cache_prompt": True,
            }
            if estimate_payload_tokens(cand_payload) <= budget:
                payload = cand_payload
            else:
                # Lightweight ~24-token model-hot warm-up (keeps GPU/VRAM ready in ~1-3s instead of timing out at 180s)
                payload = {
                    "model": model_id,
                    "messages": [{"role": "user", "content": "Ready."}],
                    "max_tokens": 1,
                    "stream": False,
                    "cache_prompt": True,
                }
            est_tok = estimate_payload_tokens(payload)
        slot_ctx = max(8192, int(bk._effective_slot_context(slot) or 32768))
        if est_tok > int(slot_ctx * 0.90):
            return False
        eff_timeout = max(5.0, min(30.0, float(timeout_sec or 18.0)))
        self.cancel_prewarm()
        with self._warm_lock:
            my_gen = self._warm_gen

        def _warm_worker() -> None:
            t0 = time.monotonic()
            wall0 = time.time()
            self._emit_thinking({"phase": "warming", "model": model_id, "slot": snum, "server": srv_name, "pct": 0, "elapsed_s": 0.0})
            done_ev = threading.Event()
            ok_flag = [False]

            def _do_req() -> None:
                conn = None
                try:
                    endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
                    parsed = urllib.parse.urlparse(endpoint)
                    host = parsed.hostname or "127.0.0.1"
                    port = parsed.port or 80
                    path = (parsed.path or "/v1/chat/completions") + (f"?{parsed.query}" if parsed.query else "")
                    conn = http.client.HTTPConnection(host, port, timeout=8.0)
                    conn.connect()
                    if conn.sock is not None:
                        conn.sock.settimeout(eff_timeout)
                    with self._warm_lock:
                        if my_gen != self._warm_gen:
                            _abort_http_conn(conn)
                            return
                        self._warm_conn = conn
                    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                    conn.request("POST", path, body=raw, headers={"Content-Type": "application/json", "Content-Length": str(len(raw))})
                    resp = conn.getresponse()
                    _ = resp.read(2048)
                    ok_flag[0] = (200 <= int(resp.status) < 300)
                except Exception:
                    ok_flag[0] = False
                finally:
                    with self._warm_lock:
                        if self._warm_conn is conn:
                            self._warm_conn = None
                    if conn is not None:
                        try:
                            conn.close()
                        except Exception:
                            pass
                    done_ev.set()

            threading.Thread(target=_do_req, daemon=True, name="auto-router-kv-prewarm-io").start()
            while not done_ev.wait(timeout=0.75):
                with self._warm_lock:
                    if my_gen != self._warm_gen:
                        return
                el = max(0.0, time.monotonic() - t0)
                pf = _read_local_prefill_progress(base_url, wall0)
                if pf is not None:
                    self._emit_thinking({
                        "phase": "warming", "model": model_id, "slot": snum, "server": srv_name,
                        "pct": pf["pct"], "tps": pf["tps"], "est_rem_s": pf["est_rem_s"], "elapsed_s": el,
                    })
                else:
                    self._emit_thinking({"phase": "warming", "model": model_id, "slot": snum, "server": srv_name, "pct": 0, "elapsed_s": el})
            with self._warm_lock:
                if my_gen != self._warm_gen:
                    return
            if ok_flag[0]:
                self._emit_thinking({"phase": "warm_ready", "model": model_id, "slot": snum, "server": srv_name, "elapsed_s": round(time.monotonic() - t0, 1)})
            else:
                self._emit_thinking({"phase": "done", "model": "", "slot": 0})

        threading.Thread(target=_warm_worker, daemon=True, name="auto-router-kv-prewarm").start()
        return True

    def stop(self) -> None:
        self.cancel_prewarm()
        srv = self._httpd
        self._httpd = None
        self.port = 0
        if srv is not None:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass

    def _handle_chat(self, handler: http.server.BaseHTTPRequestHandler, body: dict[str, Any]) -> None:
        self.cancel_prewarm()
        all_slots = list(self._slots_provider() or [])
        sel_nums = None
        if self._selected_slots_provider is not None:
            try:
                sel_nums = self._selected_slots_provider()
            except Exception:
                sel_nums = None
        is_auto_select = self._is_auto_select_active(sel_nums)
        if not is_auto_select:
            sel_set = {int(x) for x in (sel_nums or [])}
            slots = [s for s in all_slots if int(s.get("slot") or 0) in sel_set]
        elif sel_nums:
            sel_set = {int(x) for x in sel_nums}
            slots = [s for s in all_slots if int(s.get("slot") or 0) in sel_set] or all_slots
        else:
            slots = all_slots
        states = dict(self._states_provider() or {})
        with self._lock:
            cd_snap = dict(self._cooldown_until)
            prev_r_snap = dict(self._last_route)
        ctx_mgmt_note = ""
        # Proactively archive & compact for an online Local/LAN slot BEFORE build_failover_ladder() so
        # Auto-Router does NOT needlessly escalate or timeout on oversized Local/LAN payloads.
        last_u_pre, _ = _extract_texts(body)
        pre_ov = _detect_inline_override(last_u_pre)
        raw_msgs_pre = body.get("messages")
        if isinstance(raw_msgs_pre, list) and len(raw_msgs_pre) > 1:
            now_m = time.monotonic()
            online_non_cloud = [
                s for s in sorted(slots, key=lambda x: int(x.get("slot") or 0))
                if s.get("enabled", 1)
                and (s.get("model") or "").strip()
                and (s.get("tier") or "Local") != "Cloud"
                and (states.get(int(s["slot"])) or ("green", ""))[0] not in ("red", "amber")
                and cd_snap.get(int(s["slot"]), 0.0) <= now_m
            ]
            online_local = [s for s in online_non_cloud if (s.get("tier") or "Local") == "Local"]
            pref_pre: dict[str, Any] | None = None
            if not is_auto_select:
                pref_pre = online_non_cloud[0] if online_non_cloud else None
            elif pre_ov not in ("cloud", "llm3") and len(raw_msgs_pre) > 8:
                cand_pool = online_local if (online_local and pre_ov not in ("lan", "llm2")) else online_non_cloud
                if prev_r_snap.get("slot"):
                    pref_pre = next((s for s in cand_pool if int(s["slot"]) == int(prev_r_snap["slot"])), None)
                if pref_pre is None and cand_pool:
                    pref_pre = cand_pool[0]
            if pref_pre is not None and (len(raw_msgs_pre) > 8 or not is_auto_select):
                body, pre_cinfo = self._maybe_proactive_compact_for_slot(body, pref_pre, is_cloud_slot=False)
                if pre_cinfo.get("compacted") and not pre_cinfo.get("reused_anchor"):
                    ctx_mgmt_note = f" [archived {pre_cinfo['before_tokens']:,}→{pre_cinfo['after_tokens']:,} tok]"
        ladder, reason, est_tokens, is_sens = build_failover_ladder(body, slots, states, cooldown_until=cd_snap)
        if not ladder and ("exceeds" in (reason or "").lower()):
            # Option A: (1) Auto-expand managed LocalLLM context first if hardware allows;
            #           (2) Otherwise transparently compact older tool outputs/turns to fit the ceiling.
            enabled_slots = [s for s in slots if s.get("enabled", 1) and (s.get("model") or "").strip()]
            if self._local_ctx_expander is not None:
                local_cands = [s for s in enabled_slots if (s.get("tier") or "Local") == "Local"]
                for loc_s in local_cands:
                    with self._expand_lock:
                        ok_exp, new_ctx, exp_msg = self._local_ctx_expander(loc_s, est_tokens)
                    self._emit_status(exp_msg)
                    if ok_exp and new_ctx > 0:
                        snum_e = int(loc_s.get("slot") or 0)
                        bk.set_live_slot_context(snum_e, new_ctx)
                        with self._lock:
                            self._cooldown_until.pop(snum_e, None)
                            cd_snap = dict(self._cooldown_until)
                        ctx_mgmt_note = f" [LocalLLM ctx→{new_ctx:,}]"
                        # Re-read updated slots snapshot so new context_window is reflected
                        slots = [dict(s, context_window=new_ctx) if int(s.get("slot") or 0) == snum_e else s for s in slots]
                        ladder, reason, est_tokens, is_sens = build_failover_ladder(body, slots, states, cooldown_until=cd_snap)
                        if ladder:
                            break
            if not ladder and enabled_slots:
                # External Ollama dynamic context step-up via native POST /api/chat options.num_ctx (capped at 131,072)
                for oll_s in enabled_slots:
                    if not bk.is_ollama_slot(oll_s):
                        continue
                    snum_o = int(oll_s.get("slot") or 0)
                    burl_o = str(oll_s.get("base_url") or "").strip()
                    mdl_o = str(oll_s.get("model") or "").strip()
                    okey = (snum_o, mdl_o)
                    with self._lock:
                        cur_o = int(self._ollama_ctx.get(okey) or bk._effective_slot_context(oll_s) or 32768)
                        cap_o = int(self._ollama_max_cap.get(okey) or OLLAMA_DEFAULT_MAX_CTX)
                    live_o, max_o = bk.get_ollama_model_ctx_meta(burl_o, mdl_o, timeout=1.5)
                    cur_o = max(cur_o, live_o) if live_o > 0 else cur_o
                    nxt_o = pick_next_ollama_ctx(cur_o, est_tokens, model_max_ctx=max_o, ceiling_cap=cap_o)
                    if nxt_o > cur_o:
                        with self._lock:
                            self._ollama_ctx[okey] = nxt_o
                            self._cooldown_until.pop(snum_o, None)
                            cd_snap = dict(self._cooldown_until)
                        bk.set_live_slot_context(snum_o, nxt_o)
                        self._emit_status(f"Auto-expanding Ollama ({oll_s.get('name', 'LAN')}) context: {cur_o:,} → {nxt_o:,} tok...")
                        ctx_mgmt_note = f" [Ollama num_ctx→{nxt_o:,}]"
                        slots = [dict(s, context_window=nxt_o) if int(s.get("slot") or 0) == snum_o else s for s in slots]
                        ladder, reason, est_tokens, is_sens = build_failover_ladder(body, slots, states, cooldown_until=cd_snap)
                        if ladder:
                            break
            if not ladder and enabled_slots:
                max_avail_ctx = max((int(bk._effective_slot_context(s) or 32768) for s in enabled_slots), default=32768)
                with self._lock:
                    body, cinfo = compact_payload_for_context(
                        body, max_avail_ctx, target_ratio=0.80, anchor_cache=self._compaction_anchors,
                        archive_dir=self._get_archive_dir(), trigger_reason="overflow",
                    )
                if cinfo.get("compacted"):
                    self._emit_status(cinfo["summary"])
                    ctx_mgmt_note += f" [compacted {cinfo['before_tokens']:,}→{cinfo['after_tokens']:,} tok]"
                    ladder, reason, est_tokens, is_sens = build_failover_ladder(body, slots, states, cooldown_until=cd_snap)
        if not ladder:
            self._emit_status(reason)
            self._emit_exchange({
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "slot": int(slots[0]["slot"]) if (not is_auto_select and slots) else 0,
                "name": str(slots[0].get("name") or "Auto-Router") if (not is_auto_select and slots) else "Auto-Router",
                "model": str(slots[0].get("model") or AUTO_ROUTER_MODEL_ID) if (not is_auto_select and slots) else AUTO_ROUTER_MODEL_ID,
                "provider": "auto-router", "base_url": self.base_url, "reason": reason,
                "status": 503, "ok": False, "elapsed_ms": 0,
                "error_body": bk.vault.redact_secrets(str(reason)),
                "request": summarize_exchange_payload(body, include_full_on_error=True),
            })
            if not is_auto_select:
                manual_msg = _format_manual_slot_unavailable_message(slots, states, reason, all_slots)
                self._send_synthetic_chat_reply(
                    handler,
                    str(slots[0].get("model") or AUTO_ROUTER_MODEL_ID) if slots else AUTO_ROUTER_MODEL_ID,
                    manual_msg,
                    want_stream=bool(body.get("stream")),
                    slot_num=int(slots[0]["slot"]) if slots else 0,
                )
                return
            low_r = (reason or "").lower()
            if "no active (online)" in low_r or "no enabled llm" in low_r:
                srv_lbl, has_pllm = _describe_primary_server_hint(all_slots)
                start_line = (
                    "- Turn ON the LocalLLM toggle switch in the Active Project strip, OR\n"
                    if has_pllm
                    else f"- Start {srv_lbl} and ensure it is enabled in the Active Project strip, OR\n"
                )
                friendly = (
                    "No active (online) LLM server/model is currently available.\n\n"
                    "To continue:\n"
                    + start_line
                    + "- Enable/configure an online Local, LAN, or Cloud LLM server via 'Setup' in Active Project."
                )
                self._send_synthetic_chat_reply(
                    handler, AUTO_ROUTER_MODEL_ID, friendly, want_stream=bool(body.get("stream")), slot_num=0,
                )
                return
            handler._send_json(503, {"error": {"message": reason, "type": "auto_router_unavailable"}})
            return
        if ctx_mgmt_note:
            reason = f"{reason}{ctx_mgmt_note}"

        # Guard B: Repeated identical tool-call loop protection (steer at 3x; stop Cloud spend at 4x)
        rep_cnt, rep_tool = detect_stuck_tool_loop(body)
        want_stream = bool(body.get("stream"))
        if rep_cnt >= 4 and (ladder[0].get("tier") or "Local") == "Cloud":
            guard_msg = (
                f"[Auto-Router Cost Guard] Stopped repeated identical tool loop ('{rep_tool}' called {rep_cnt}x in a row) "
                "before billing Cloud tokens. Please clarify your instruction or guide the next step."
            )
            self._emit_status(guard_msg)
            self._send_synthetic_chat_reply(handler, str(ladder[0].get("model") or AUTO_ROUTER_MODEL_ID), guard_msg, want_stream=want_stream, slot_num=int(ladder[0].get("slot") or 0))
            return
        if rep_cnt >= 3:
            body = inject_loop_breaker_hint(body, rep_tool, rep_cnt)
            self._emit_status(f"Loop guard: steered model after {rep_cnt}x repeated '{rep_tool}' call.")

        hide_thinking = not self._should_show_thinking()
        _strip_inline_override(body)
        sens_level, _ = detect_payload_sensitivity(*_extract_message_texts(body))
        auto_confirm_on = bool(self._on_confirm_switch is not None and self._is_auto_select_active(sel_nums))
        slots_by_num = {int(s.get("slot") or 0): s for s in slots if int(s.get("slot") or 0) > 0}
        with self._lock:
            prev_route = dict(self._last_route)
        baseline_info: dict[str, Any] | None = None
        if auto_confirm_on:
            if prev_route.get("slot"):
                baseline_info = {
                    "slot": int(prev_route.get("slot") or 0),
                    "name": str(prev_route.get("name") or f"LLM {prev_route.get('slot')}"),
                    "tier": str(prev_route.get("tier") or ""),
                    "model": str(prev_route.get("model") or ""),
                }
            else:
                en_sorted = sorted(
                    [s for s in slots if s.get("enabled", 1) and (s.get("model") or "").strip()],
                    key=lambda x: int(x.get("slot") or 99),
                )
                if en_sorted:
                    p0 = en_sorted[0]
                    baseline_info = {
                        "slot": int(p0.get("slot") or 0),
                        "name": str(p0.get("name") or f"LLM {p0.get('slot')}"),
                        "tier": str(p0.get("tier") or "Local"),
                        "model": str(p0.get("model") or ""),
                    }

        last_err = "All eligible LLM slots failed."
        fail_err_for_switch = ""
        declined_msg = ""
        declined_action = ""
        conv_key_sw = _compaction_anchor_key(body.get("messages") or [], 0)
        attempted_slots: set[int] = set()
        last_attempted_slot: dict[str, Any] | None = None
        sse_headers_sent = False
        queue_slots: list[tuple[dict[str, Any], bool]] = [(s, False) for s in (ladder if is_auto_select else ladder[:1])]
        idx = 0
        while idx < len(queue_slots):
            slot, stay_compacted = queue_slots[idx]
            idx += 1
            snum = int(slot.get("slot") or 0)
            cand_model = str(slot.get("model") or "").strip()
            if auto_confirm_on and baseline_info is not None:
                cur_snum = int(baseline_info.get("slot") or 0)
                cur_model = str(baseline_info.get("model") or "").strip()
                if (snum, cand_model) != (cur_snum, cur_model):
                    cur_slot_obj = slots_by_num.get(cur_snum)
                    cur_st = (states.get(cur_snum) or ("green", ""))[0]
                    cur_offline = (cur_st == "red") or (cur_slot_obj is None)
                    from_ctx = int(bk._effective_slot_context(cur_slot_obj) or 0) if cur_slot_obj else 0
                    to_ctx = int(bk._effective_slot_context(slot) or 0)
                    why_sw, is_mand = self._build_switch_reason(
                        baseline_info, slot, reason,
                        fail_err=fail_err_for_switch, est_tokens=est_tokens,
                        from_ctx=from_ctx, to_ctx=to_ctx, cur_offline=cur_offline,
                    )
                    sw_key = (conv_key_sw, cur_snum, snum)
                    with self._lock:
                        cached_dec = self._declined_switches.get(sw_key, "")
                    if cached_dec:
                        decision = cached_dec
                    else:
                        decision = self._request_switch_approval(
                            baseline_info, slot, why_sw,
                            est_tokens=est_tokens, from_ctx=from_ctx, to_ctx=to_ctx,
                            is_mandatory=is_mand, cur_offline=cur_offline,
                        )
                        if decision in ("stay", "cancel", "new_session"):
                            with self._lock:
                                if len(self._declined_switches) >= 32 and sw_key not in self._declined_switches:
                                    self._declined_switches.pop(next(iter(self._declined_switches)))
                                self._declined_switches[sw_key] = decision
                    if decision == "switch":
                        self._emit_status(f"User approved LLM switch -> LLM {snum} ({slot.get('name', '')} / {cand_model}).")
                        baseline_info = {
                            "slot": snum,
                            "name": str(slot.get("name") or f"LLM {snum}"),
                            "tier": str(slot.get("tier") or ""),
                            "model": cand_model,
                        }
                    else:
                        declined_action = decision
                        declined_msg = (
                            f"LLM switch from LLM {cur_snum} ({cur_model}) to LLM {snum} ({cand_model}) "
                            "was declined by user."
                        )
                        if decision == "new_session":
                            declined_msg = (
                                f"Started a fresh Cline session instead of switching to LLM {snum} ({cand_model}). "
                                "Please send your prompt again in the new session."
                            )
                        self._emit_status(f"{declined_msg} Staying on LLM {cur_snum}.")
                        if not cached_dec:
                            self._emit_exchange({
                                "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                "slot": snum, "name": str(slot.get("name") or f"LLM {snum}"), "model": cand_model,
                                "provider": str(slot.get("provider") or "openai"), "base_url": str(slot.get("base_url") or ""),
                                "reason": why_sw, "status": 409, "ok": False, "elapsed_ms": 0,
                                "error_body": bk.vault.redact_secrets(f"{declined_msg} [choice={decision}] ({why_sw})"),
                                "request": summarize_exchange_payload(body, include_full_on_error=False),
                            })
                        if decision == "new_session":
                            break
                        # If user chose stay/compact and current slot is online & not yet tried, retry compacted on current slot!
                        if decision in ("stay", "compact") and cur_slot_obj is not None and (not cur_offline) and cur_snum not in attempted_slots:
                            queue_slots.insert(idx, (cur_slot_obj, True))
                        continue
            attempted_slots.add(snum)
            last_attempted_slot = slot
            base_url, model_id, api_key = _resolve_slot_upstream(
                slot, vault_path=self._vault_path, data_dir=self._data_dir,
            )
            if not base_url or not model_id:
                last_err = f"LLM {snum} missing base_url or model."
                fail_err_for_switch = last_err
                self.mark_slot_failed(snum)
                continue
            prov = (slot.get("provider") or "openai").strip().lower()
            is_cloud_slot = ((slot.get("tier") or "Local") == "Cloud") or (prov == "gemini")
            with self._lock:
                sig_snapshot = dict(self._thought_signatures)
                sticky_oll_ctx = int(self._ollama_ctx.get((snum, model_id)) or 0) if bk.is_ollama_slot(slot) else 0
            req_body = dict(body)
            is_local_tier = (slot.get("tier") or "Local") == "Local"
            fast_local_chat = False
            if not is_cloud_slot:
                req_body, fast_local_chat = compact_local_conversational_payload(req_body, is_local=is_local_tier)
                if not fast_local_chat:
                    req_body, _pruned_t = prune_unused_local_tools(req_body, is_cloud=False)
                    req_body, _saved_tc = compact_local_tool_schemas(req_body, is_cloud=False)
                    # Snapshot exact (system, compacted_tools) prefix per mode for diagnostics / KV cache alignment
                    _arch_d = self._get_archive_dir()
                    if _arch_d is not None and isinstance(req_body.get("messages"), list) and req_body["messages"]:
                        _sys0 = req_body["messages"][0]
                        if isinstance(_sys0, dict) and _sys0.get("role") in ("system", "developer"):
                            _m_snap = detect_latest_session_mode(req_body["messages"]) or "plan"
                            save_kv_prefix_snapshot(
                                _arch_d, _m_snap, _sys0, req_body.get("tools") or [],
                                redact_fn=bk.vault.redact_secrets,
                            )
                    req_body, _cinfo_pro = self._maybe_proactive_compact_for_slot(req_body, slot, is_cloud_slot=False)
            if stay_compacted:
                stay_ctx = int(bk._effective_slot_context(slot) or 32768)
                with self._lock:
                    req_body, cinfo_s = compact_payload_for_context(
                        req_body, stay_ctx, target_ratio=0.78, anchor_cache=self._compaction_anchors,
                        archive_dir=self._get_archive_dir(), trigger_reason="stay_compacted",
                    )
                if cinfo_s.get("compacted"):
                    self._emit_status(f"Staying on LLM {snum}: {cinfo_s['summary']}")
            if is_cloud_slot:
                if sens_level == "tool_only":
                    req_body = redact_tool_secrets_for_cloud(req_body)
                req_body, hy_note = apply_cloud_spend_hygiene(
                    req_body, est_tokens_fn=estimate_payload_tokens, trim_fn=_trim_text_head_tail,
                )
                if hy_note:
                    self._emit_status(f"Cloud spend guard: {hy_note}")
            fwd_body = sanitize_payload_for_provider(req_body, prov, base_url, thought_sig_cache=sig_snapshot)
            fwd_body["model"] = model_id
            use_ollama_native = bool(sticky_oll_ctx > 0 and bk.is_ollama_slot(slot))
            # Enable llama-server Slot-0 KV prefix caching on localhost OpenAI requests so Turn 2+ skips prefill
            if (not is_cloud_slot) and (not use_ollama_native) and bk.is_localhost_url(base_url):
                fwd_body["cache_prompt"] = True
            ema_key = f"{snum}:{model_id}"
            est_think = self._get_est_think_sec(ema_key)
            t_req_start = time.monotonic()
            self._emit_thinking({"phase": "thinking", "model": model_id, "slot": snum, "elapsed_s": 0.0, "est_rem_s": est_think, "pct": 5})
            if prov == "gemini" and not (fwd_body.get("tools") or fwd_body.get("functions")):
                ok_g, st_g, ctype_g, out_g = _forward_gemini_slot(
                    slot, fwd_body, api_key, want_stream=want_stream, timeout=self._upstream_timeout,
                )
                if not ok_g:
                    self._emit_thinking({"phase": "done", "model": model_id, "slot": snum})
                    err_g = out_g.decode("utf-8", errors="replace")[:500]
                    last_err = f"LLM {snum} Gemini error: {err_g[:200]}"
                    self._emit_exchange({
                        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                        "slot": snum, "name": str(slot.get("name") or f"LLM {snum}"), "model": model_id,
                        "provider": prov, "base_url": base_url, "reason": reason,
                        "status": st_g, "ok": False, "elapsed_ms": int((time.monotonic() - t_req_start) * 1000),
                        "error_body": bk.vault.redact_secrets(err_g),
                        "request": summarize_exchange_payload(fwd_body, include_full_on_error=True),
                    })
                    self.mark_slot_failed(snum)
                    fail_err_for_switch = last_err
                    continue
                if hide_thinking and not want_stream:
                    out_g = filter_non_streaming_response(out_g, hide_thinking=True)
                el_ms = int((time.monotonic() - t_req_start) * 1000)
                self._record_think_duration(ema_key, el_ms / 1000.0)
                self._emit_thinking({"phase": "done", "model": model_id, "slot": snum})
                self._emit_exchange({
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "slot": snum, "name": str(slot.get("name") or f"LLM {snum}"), "model": model_id,
                    "provider": prov, "base_url": base_url, "reason": f"{reason} (failover)" if idx > 1 else reason,
                    "status": st_g, "ok": True, "elapsed_ms": el_ms,
                    "response_preview": bk.vault.redact_secrets(out_g.decode("utf-8", errors="replace")[:500]),
                    "request": summarize_exchange_payload(fwd_body, include_full_on_error=False),
                })
                eff_reason = f"{reason} (failover)" if idx > 1 else reason
                route_info = {
                    "slot": snum, "name": str(slot.get("name") or f"LLM {snum}"),
                    "tier": str(slot.get("tier") or "Cloud"), "model": model_id,
                    "reason": eff_reason, "est_tokens": est_tokens,
                    "sensitive": is_sens, "failed_over": idx > 1, "ts": time.strftime("%H:%M:%S"),
                }
                with self._lock:
                    self._cooldown_until.pop(snum, None)
                    self._last_route = route_info
                if self._on_route:
                    try:
                        self._on_route(route_info)
                    except Exception:
                        pass
                if sse_headers_sent and want_stream:
                    handler.wfile.write(out_g)
                    handler.wfile.flush()
                else:
                    handler.send_response(st_g)
                    handler.send_header("Content-Type", ctype_g)
                    handler.send_header("Content-Length", str(len(out_g)))
                    handler.send_header("X-Auto-Router-Slot", str(snum))
                    handler.send_header("X-Auto-Router-Model", model_id)
                    handler.send_header("Connection", "close")
                    handler.end_headers()
                    handler.wfile.write(out_g)
                return
            conn: http.client.HTTPConnection | None = None
            sse_sent_ref: list[bool] = [sse_headers_sent]
            try:
                slot_name = str(slot.get("name") or f"LLM {snum}")
                load_info = self._probe_slot_load_state(slot, model_id, api_key) if not is_cloud_slot else {"online": True, "available": True, "state": "loaded", "backend": "cloud"}
                if (not is_cloud_slot) and (not bk.is_slot_model_changeable(slot)[0]) and str(load_info.get("state") or "").lower() == "unloaded":
                    last_err = f"LAN server {slot_name} is not currently running '{model_id}' (model changes are disabled on LAN servers)."
                    self._emit_status(last_err)
                    continue
                eff_timeout, is_cold_load = self._compute_slot_wait_budget(
                    load_info,
                    is_cloud=is_cloud_slot,
                    has_backup=(idx < len(queue_slots)),
                    est_tokens=estimate_payload_tokens(fwd_body),
                )
                allow_early_sse = bool((not is_cloud_slot) and load_info.get("online") and load_info.get("available"))
                if is_cold_load:
                    self._emit_status(f"Loading model '{model_id}' on {slot_name} (server online; cold load budget {int(eff_timeout)}s)...")
                    self._emit_thinking({"phase": "loading", "model": model_id, "slot": snum, "server": slot_name, "elapsed_s": 0.0})
                if use_ollama_native:
                    oll_payload = build_ollama_chat_payload(fwd_body, model_id, num_ctx=sticky_oll_ctx)
                    open_fn = lambda: open_ollama_chat_request(base_url, oll_payload, api_key, timeout=eff_timeout)
                else:
                    open_fn = lambda: _open_upstream_request(base_url, fwd_body, api_key, timeout=eff_timeout)
                conn, resp, sse_headers_sent = self._open_upstream_with_keepalive(
                    handler, open_fn, want_stream=want_stream, sse_headers_sent=sse_headers_sent,
                    snum=snum, model_id=model_id, slot_name=slot_name, is_cold_load=is_cold_load,
                    allow_early_sse=allow_early_sse, t_req_start=t_req_start,
                    base_url=base_url, is_cloud_slot=is_cloud_slot, sse_sent_ref=sse_sent_ref,
                )
                status = int(resp.status)
                # Ollama OOM / HTTP 500 fallback when expanded num_ctx was too large for the remote host:
                if use_ollama_native and status >= 500:
                    err_txt = resp.read(4096).decode("utf-8", errors="replace")
                    conn.close()
                    conn = None
                    fallback_ctx = max(32768, sticky_oll_ctx - 32768)
                    with self._lock:
                        self._ollama_max_cap[(snum, model_id)] = fallback_ctx
                        self._ollama_ctx[(snum, model_id)] = fallback_ctx
                    bk.set_live_slot_context(snum, fallback_ctx)
                    with self._lock:
                        comp_b, cinfo = compact_payload_for_context(
                            fwd_body, fallback_ctx, target_ratio=0.78, anchor_cache=self._compaction_anchors,
                        )
                    if cinfo.get("compacted"):
                        self._emit_status(f"Ollama HTTP {status} at num_ctx={sticky_oll_ctx:,}; capped to {fallback_ctx:,} & {cinfo['summary']}")
                        fwd_body = comp_b
                        sticky_oll_ctx = fallback_ctx
                        oll_payload = build_ollama_chat_payload(fwd_body, model_id, num_ctx=sticky_oll_ctx)
                        conn, resp = open_ollama_chat_request(base_url, oll_payload, api_key, timeout=eff_timeout)
                        status = int(resp.status)
                    else:
                        last_err = f"LLM {snum} Ollama HTTP {status}: {err_txt[:220]}"
                        self.mark_slot_failed(snum)
                        continue
                if status >= 500 or status == 429:
                    err_txt = resp.read(4096).decode("utf-8", errors="replace")
                    extra_hint = ""
                    if status == 500 and "failed to load" in err_txt.lower() and (slot.get("tier") or "Local") == "Local":
                        try:
                            h_txt = get_last_llama_load_error(bk.IDE_ROOT)
                            if h_txt:
                                extra_hint = f" | Cause: {h_txt}"
                        except Exception:
                            pass
                    last_err = f"LLM {snum} HTTP {status}: {err_txt[:220]}{extra_hint}"
                    self._emit_exchange({
                        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                        "slot": snum, "name": str(slot.get("name") or f"LLM {snum}"), "model": model_id,
                        "provider": prov, "base_url": base_url, "reason": reason,
                        "status": status, "ok": False, "elapsed_ms": int((time.monotonic() - t_req_start) * 1000),
                        "error_body": bk.vault.redact_secrets(err_txt[:1200]),
                        "request": summarize_exchange_payload(fwd_body, include_full_on_error=True),
                    })
                    self.mark_slot_failed(snum)
                    fail_err_for_switch = last_err
                    conn.close()
                    continue
                if status >= 400:
                    err_bytes = resp.read(8192)
                    err_txt = err_bytes.decode("utf-8", errors="replace")
                    self._emit_exchange({
                        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                        "slot": snum, "name": str(slot.get("name") or f"LLM {snum}"), "model": model_id,
                        "provider": prov, "base_url": base_url, "reason": reason,
                        "status": status, "ok": False, "elapsed_ms": int((time.monotonic() - t_req_start) * 1000),
                        "error_body": bk.vault.redact_secrets(err_txt[:1600]),
                        "request": summarize_exchange_payload(fwd_body, include_full_on_error=True),
                    })
                    if _CTX_OVERFLOW_STATUS_RE.search(err_txt):
                        ov_learn = bk.parse_context_overflow_error(err_txt)
                        if ov_learn and ov_learn[1] and int(ov_learn[1]) > 0:
                            bk.set_live_slot_context(snum, int(ov_learn[1]))
                        self.mark_slot_failed(snum)
                    if idx < len(queue_slots):
                        last_err = f"LLM {snum} HTTP {status}: {err_txt[:220]}"
                        fail_err_for_switch = last_err
                        conn.close()
                        continue
                    # Reactive auto-recovery on final slot:
                    # (1) Managed LocalLLM -> auto-grow ctx-size, (2) Ollama -> retry with larger num_ctx,
                    # (3) External server -> compact conversation history.
                    if _CTX_OVERFLOW_STATUS_RE.search(err_txt) and not getattr(self, "_in_reactive_retry", False):
                        ov = bk.parse_context_overflow_error(err_txt)
                        req_t = int(ov[0]) if ov else max(est_tokens + 2048, 36000)
                        avail_t = int(ov[1]) if (ov and ov[1]) else int(bk._effective_slot_context(slot) or 32768)
                        if avail_t > 0:
                            bk.set_live_slot_context(snum, avail_t)
                        conn.close()
                        conn = None
                        retry_body = None
                        if self._local_ctx_expander is not None and (slot.get("tier") or "Local") == "Local":
                            with self._expand_lock:
                                ok_exp, new_ctx, exp_msg = self._local_ctx_expander(slot, req_t)
                            self._emit_status(exp_msg)
                            if ok_exp and new_ctx > 0:
                                bk.set_live_slot_context(snum, new_ctx)
                                with self._lock:
                                    self._cooldown_until.pop(snum, None)
                                retry_body = dict(fwd_body)
                        if retry_body is None and (":11434" in (base_url or "") or "ollama" in str(slot.get("name") or "").lower()):
                            want_ollama_ctx = max(32768, min(131072, ((req_t + 4096) // 4096 + 1) * 4096))
                            ol_body = dict(fwd_body)
                            ol_opts = dict(ol_body.get("options") or {}) if isinstance(ol_body.get("options"), dict) else {}
                            ol_opts["num_ctx"] = want_ollama_ctx
                            ol_body["options"] = ol_opts
                            self._emit_status(f"Auto-expanding Ollama context to {want_ollama_ctx:,} tokens and retrying...")
                            retry_body = ol_body
                        if retry_body is None:
                            with self._lock:
                                comp_b, cinfo = compact_payload_for_context(
                                    fwd_body, avail_t, target_ratio=0.76, anchor_cache=self._compaction_anchors,
                                )
                            if cinfo.get("compacted"):
                                self._emit_status(cinfo["summary"])
                                retry_body = comp_b
                        if retry_body is not None:
                            conn, resp = _open_upstream_request(base_url, retry_body, api_key, timeout=self._upstream_timeout)
                            status = int(resp.status)
                            if status < 400:
                                fwd_body = retry_body
                            else:
                                err_bytes = resp.read(8192)
                                err_txt = err_bytes.decode("utf-8", errors="replace")
                    if status >= 400:
                        self._emit_thinking({"phase": "done", "model": model_id, "slot": snum})
                        friendly_msg = format_user_friendly_router_error(
                            status, err_txt,
                            slot_name=str(slot.get("name") or f"LLM {snum}"),
                            model_id=model_id, base_url=base_url, snum=snum,
                        )
                        try:
                            bk.log_error(
                                "auto_router_upstream_http",
                                f"LLM {snum} ({model_id}) HTTP {status}: {err_txt[:500]}",
                                context={"slot": snum, "model": model_id, "base_url": base_url, "status": status},
                            )
                        except Exception:
                            pass
                        if sse_headers_sent:
                            self._write_sse_chunk(handler, {"id": "chatcmpl-err", "object": "chat.completion.chunk", "created": int(time.time()), "model": model_id, "choices": [{"index": 0, "delta": {"content": friendly_msg}, "finish_reason": "stop"}]})
                            handler.wfile.write(b"data: [DONE]\n\n")
                            handler.wfile.flush()
                        elif want_stream:
                            self._send_synthetic_chat_reply(handler, model_id, friendly_msg, want_stream=True, slot_num=snum)
                        else:
                            out_b = json.dumps({"error": {"message": friendly_msg, "type": "user_friendly_error"}}).encode("utf-8")
                            handler.send_response(status)
                            handler.send_header("Content-Type", "application/json")
                            handler.send_header("Content-Length", str(len(out_b)))
                            handler.send_header("Connection", "close")
                            handler.end_headers()
                            handler.wfile.write(out_b)
                        if conn is not None:
                            conn.close()
                        return

                eff_reason = f"{reason} (failover)" if idx > 1 else reason
                route_info = {
                    "slot": snum, "name": str(slot.get("name") or f"LLM {snum}"),
                    "tier": str(slot.get("tier") or "Local"), "model": model_id,
                    "reason": eff_reason, "est_tokens": est_tokens,
                    "sensitive": is_sens, "failed_over": idx > 1,
                    "ts": time.strftime("%H:%M:%S"),
                }
                with self._lock:
                    self._cooldown_until.pop(snum, None)
                    self._last_route = route_info
                if self._on_route:
                    try:
                        self._on_route(route_info)
                    except Exception:
                        pass

                ctype = "text/event-stream" if (want_stream or (not use_ollama_native and "text/event-stream" in (resp.getheader("Content-Type") or "").lower())) else "application/json"
                if want_stream or "text/event-stream" in ctype.lower():
                    if not sse_headers_sent:
                        self._send_sse_headers(handler, status, snum, model_id)
                        sse_headers_sent = True
                    tfilter, loop_guard, conn = self._stream_upstream_to_client(
                        handler, conn, resp, status=status, snum=snum, model_id=model_id,
                        prov=prov, base_url=base_url, ema_key=ema_key, est_think=est_think,
                        t_req_start=t_req_start, hide_thinking=hide_thinking,
                        is_cloud_slot=is_cloud_slot, use_ollama_native=use_ollama_native,
                        headers_already_sent=True, first_token_timeout=eff_timeout,
                        is_cold_load=is_cold_load, slot_name=slot_name,
                    )
                    self._emit_thinking({"phase": "done", "model": model_id, "slot": snum})
                    self._emit_exchange({
                        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                        "slot": snum, "name": str(slot.get("name") or f"LLM {snum}"), "model": model_id,
                        "provider": prov, "base_url": base_url,
                        "reason": f"{eff_reason} [loop-stopped: {loop_guard.reason}]" if loop_guard.tripped else eff_reason,
                        "status": status, "ok": True, "elapsed_ms": int((time.monotonic() - t_req_start) * 1000),
                        "streamed": True, "think_chars": tfilter.think_chars, "loop_stopped": bool(loop_guard.tripped),
                        "request": summarize_exchange_payload(fwd_body, include_full_on_error=False),
                    })
                else:
                    raw_resp_bytes = resp.read()
                    if use_ollama_native:
                        try:
                            oll_doc = json.loads(raw_resp_bytes.decode("utf-8", errors="replace"))
                            raw_resp_bytes = ollama_response_to_openai_json(oll_doc, model_id, f"chatcmpl-oll-{int(time.time())}")
                        except Exception:
                            pass
                    if prov == "gemini" or "/v1beta/openai" in base_url.lower():
                        try:
                            _capture_thought_signatures(
                                json.loads(raw_resp_bytes.decode("utf-8", errors="replace")),
                                self._thought_signatures,
                                lock=self._lock,
                            )
                        except Exception:
                            pass
                    out_bytes = filter_non_streaming_response(raw_resp_bytes, hide_thinking=hide_thinking)
                    el_ms = int((time.monotonic() - t_req_start) * 1000)
                    self._record_think_duration(ema_key, el_ms / 1000.0)
                    self._emit_thinking({"phase": "done", "model": model_id, "slot": snum})
                    self._emit_exchange({
                        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                        "slot": snum, "name": str(slot.get("name") or f"LLM {snum}"), "model": model_id,
                        "provider": prov, "base_url": base_url, "reason": eff_reason,
                        "status": status, "ok": True, "elapsed_ms": el_ms,
                        "response_preview": bk.vault.redact_secrets(out_bytes.decode("utf-8", errors="replace")[:500]),
                        "request": summarize_exchange_payload(fwd_body, include_full_on_error=False),
                    })
                    handler.send_response(status)
                    handler.send_header("Content-Type", ctype)
                    handler.send_header("Content-Length", str(len(out_bytes)))
                    handler.send_header("X-Auto-Router-Slot", str(snum))
                    handler.send_header("X-Auto-Router-Model", model_id)
                    handler.send_header("Connection", "close")
                    handler.end_headers()
                    handler.wfile.write(out_bytes)
                if conn is not None:
                    conn.close()
                return
            except Exception as ex:
                sse_headers_sent = bool(sse_headers_sent or sse_sent_ref[0])
                last_err = f"LLM {snum} error: {ex}"
                fail_err_for_switch = last_err
                self._emit_exchange({
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "slot": snum, "name": str(slot.get("name") or f"LLM {snum}"), "model": model_id,
                    "provider": prov, "base_url": base_url, "reason": reason,
                    "status": 0, "ok": False, "elapsed_ms": int((time.monotonic() - t_req_start) * 1000),
                    "error_body": bk.vault.redact_secrets(str(ex)),
                    "request": summarize_exchange_payload(fwd_body, include_full_on_error=True),
                })
                self.mark_slot_failed(snum)
                _abort_http_conn(conn, locals().get("resp"))
                continue
        self._emit_thinking({"phase": "done", "model": "", "slot": 0})
        if (not is_auto_select) and last_attempted_slot is not None:
            manual_fail = _format_manual_slot_failure_message(last_attempted_slot, last_err, all_slots, states)
            m_id = str(last_attempted_slot.get("model") or AUTO_ROUTER_MODEL_ID)
            m_snum = int(last_attempted_slot.get("slot") or 0)
            if sse_headers_sent:
                self._write_sse_chunk(handler, {"id": "chatcmpl-fail", "object": "chat.completion.chunk", "created": int(time.time()), "model": m_id, "choices": [{"index": 0, "delta": {"content": manual_fail}, "finish_reason": "stop"}]})
                handler.wfile.write(b"data: [DONE]\n\n")
                handler.wfile.flush()
                return
            if want_stream:
                self._send_synthetic_chat_reply(handler, m_id, manual_fail, want_stream=True, slot_num=m_snum)
                return
            handler._send_json(502, {"error": {"message": manual_fail, "type": "manual_llm_failed"}})
            return
        final_err_msg = declined_msg if (declined_msg and len(attempted_slots) <= 1) else f"Auto-Router failover exhausted: {last_err}"
        final_code = 409 if (declined_msg and len(attempted_slots) <= 1) else 502
        if not attempted_slots:
            self._emit_exchange({
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "slot": 0, "name": "Auto-Router", "model": AUTO_ROUTER_MODEL_ID,
                "provider": "auto-router", "base_url": self.base_url, "reason": reason,
                "status": final_code, "ok": False, "elapsed_ms": 0,
                "error_body": bk.vault.redact_secrets(final_err_msg),
                "request": summarize_exchange_payload(body, include_full_on_error=False),
            })
        if sse_headers_sent:
            msg_out = (
                declined_msg
                if (declined_msg and len(attempted_slots) <= 1)
                else (
                    f"[Auto-Router] Request failed: {last_err}\n\n"
                    "Options to continue:\n"
                    "- Retry once the LLM server is responsive, or click 'Clear Cline' to reduce context,\n"
                    "- Adjust Context Window / model in LLM 'Setup', OR select another online LLM."
                )
            )
            self._write_sse_chunk(handler, {"id": "chatcmpl-fail", "object": "chat.completion.chunk", "created": int(time.time()), "model": AUTO_ROUTER_MODEL_ID, "choices": [{"index": 0, "delta": {"content": msg_out}, "finish_reason": "stop"}]})
            handler.wfile.write(b"data: [DONE]\n\n")
            handler.wfile.flush()
            return
        if declined_msg and (not attempted_slots or len(attempted_slots) <= 1):
            # On streaming Cline requests, return a clean HTTP 200 SSE guidance reply so Cline's built-in
            # 4xx auto-retry loop does NOT immediately re-send the request and spam the user again!
            if want_stream:
                srv_lbl_e, has_pllm_e = _describe_primary_server_hint(all_slots)
                ctx_hint_e = (
                    "- Increase the Context Window in LLM 'Setup' (or turn ON LocalLLM if stopped), OR\n"
                    if has_pllm_e
                    else f"- Increase the Context Window in LLM 'Setup' (or start {srv_lbl_e} if stopped), OR\n"
                )
                guidance = (
                    declined_msg
                    if declined_action == "new_session"
                    else (
                        f"[Auto-Router] {declined_msg}\n\n"
                        "Because the current LLM could not complete this request as-is, you can:\n"
                        "- Click 'Clear Cline' to archive & clear accumulated context and continue on your Local LLM,\n"
                        + ctx_hint_e
                        + "- Select another online LLM in the Active Project dropdown."
                    )
                )
                self._send_synthetic_chat_reply(handler, AUTO_ROUTER_MODEL_ID, guidance, want_stream=True, slot_num=0)
                return
            handler._send_json(409, {"error": {"message": declined_msg, "type": "user_declined_llm_switch"}})
            return
        handler._send_json(502, {"error": {"message": f"Auto-Router failover exhausted: {last_err}"}})


_ACTIVE_ROUTER: AutoRouterServer | None = None
_ROUTER_LOCK = threading.Lock()


def start_auto_router(
    slots_provider: Callable[[], list[dict[str, Any]]],
    states_provider: Callable[[], dict[int, tuple[str, str]]],
    *,
    vault_path: Path | None = None,
    data_dir: Path | None = None,
    on_route: Callable[[dict[str, Any]], None] | None = None,
    show_thinking_provider: Callable[[], bool] | None = None,
    selected_slots_provider: Callable[[], list[int] | None] | None = None,
    on_thinking_progress: Callable[[dict[str, Any]], None] | None = None,
    on_exchange: Callable[[dict[str, Any]], None] | None = None,
    local_ctx_expander: Callable[[dict[str, Any], int], tuple[bool, int, str]] | None = None,
    on_status: Callable[[str], None] | None = None,
    on_confirm_switch: Callable[[dict[str, Any]], bool] | None = None,
    is_auto_select_provider: Callable[[], bool] | None = None,
    on_confirm_loop_stop: Callable[[dict[str, Any]], bool] | None = None,
    on_chat_ui_exit: Callable[[], None] | None = None,
    archive_dir_provider: Callable[[], Path | str | None] | None = None,
) -> AutoRouterServer:
    global _ACTIVE_ROUTER
    with _ROUTER_LOCK:
        if _ACTIVE_ROUTER is not None and _ACTIVE_ROUTER.is_running:
            _ACTIVE_ROUTER._slots_provider = slots_provider
            _ACTIVE_ROUTER._states_provider = states_provider
            _ACTIVE_ROUTER._vault_path = vault_path
            _ACTIVE_ROUTER._data_dir = data_dir
            _ACTIVE_ROUTER._on_route = on_route
            if show_thinking_provider is not None:
                _ACTIVE_ROUTER._show_thinking_provider = show_thinking_provider
            if selected_slots_provider is not None:
                _ACTIVE_ROUTER._selected_slots_provider = selected_slots_provider
            if on_thinking_progress is not None:
                _ACTIVE_ROUTER._on_thinking_progress = on_thinking_progress
            if on_exchange is not None:
                _ACTIVE_ROUTER._on_exchange = on_exchange
            if local_ctx_expander is not None:
                _ACTIVE_ROUTER._local_ctx_expander = local_ctx_expander
            if on_status is not None:
                _ACTIVE_ROUTER._on_status = on_status
            if on_confirm_switch is not None:
                _ACTIVE_ROUTER._on_confirm_switch = on_confirm_switch
            if is_auto_select_provider is not None:
                _ACTIVE_ROUTER._is_auto_select_provider = is_auto_select_provider
            if on_confirm_loop_stop is not None:
                _ACTIVE_ROUTER._on_confirm_loop_stop = on_confirm_loop_stop
            if on_chat_ui_exit is not None:
                _ACTIVE_ROUTER._on_chat_ui_exit = on_chat_ui_exit
            if archive_dir_provider is not None:
                _ACTIVE_ROUTER._archive_dir_provider = archive_dir_provider
            return _ACTIVE_ROUTER
        srv = AutoRouterServer(
            slots_provider, states_provider,
            vault_path=vault_path, data_dir=data_dir, on_route=on_route,
            show_thinking_provider=show_thinking_provider,
            selected_slots_provider=selected_slots_provider,
            on_thinking_progress=on_thinking_progress,
            on_exchange=on_exchange,
            local_ctx_expander=local_ctx_expander,
            on_status=on_status,
            on_confirm_switch=on_confirm_switch,
            is_auto_select_provider=is_auto_select_provider,
            on_confirm_loop_stop=on_confirm_loop_stop,
            on_chat_ui_exit=on_chat_ui_exit,
            archive_dir_provider=archive_dir_provider,
        )
        srv.start()
        _ACTIVE_ROUTER = srv
        return srv


def get_auto_router() -> AutoRouterServer | None:
    return _ACTIVE_ROUTER


def stop_auto_router() -> None:
    global _ACTIVE_ROUTER
    with _ROUTER_LOCK:
        if _ACTIVE_ROUTER is not None:
            _ACTIVE_ROUTER.stop()
            _ACTIVE_ROUTER = None


def compute_plan_fingerprint(plan_outline: str) -> str:
    """Return a deterministic 24-char SHA-256 fingerprint for a substantive plan outline, or '' if empty/trivial."""
    norm = " ".join(str(plan_outline or "").split())
    if len(norm) < 40:
        return ""
    return hashlib.sha256(norm.encode("utf-8", errors="replace")).hexdigest()[:24]


def extract_latest_plan_outline(
    turns: list[tuple[str, str]],
    *,
    max_user_chars: int = 3000,
    max_plan_chars: int = 12000,
) -> tuple[str, str]:
    """Extract the redacted (user_request, latest_plan_outline) pair from a Cline session's turns."""
    user_req = ""
    plan_txt = ""
    for role, raw in turns:
        r = str(role or "").strip().lower()
        t = bk.vault.redact_secrets(str(raw or "")).strip()
        if not t:
            continue
        if r == "user":
            if not user_req or len(t) >= 40:
                user_req = t
        elif r == "assistant":
            # Prefer substantive outlines/plans over trivial 1-line acks
            if len(t) >= 80 or not plan_txt:
                plan_txt = t
    if len(user_req) > max_user_chars:
        user_req = _trim_text_head_tail(user_req, max_user_chars, "user prompt")
    if len(plan_txt) > max_plan_chars:
        plan_txt = _trim_text_head_tail(plan_txt, max_plan_chars, "plan outline")
    return user_req, plan_txt


def build_cloud_plan_verification_prompt(
    user_request: str,
    plan_outline: str,
    *,
    project_name: str = "",
    project_type: str = "",
) -> tuple[str, str]:
    """Build (system_prompt, user_prompt) for a low-token Cloud LLM verification of a Local LLM plan."""
    sys_p = (
        "You are a senior software & systems reviewer providing a concise, critical second opinion "
        "on a proposed Plan-mode implementation outline produced by a local LLM before the user approves Act mode. "
        "Focus strictly on real bugs, missed edge cases, security/data-loss risks, missing tests, and concrete improvements. "
        "Respond with clear Markdown sections:\n"
        "1. **Verdict:** `APPROVE`, `REVISE`, or `BLOCK` (1-line summary)\n"
        "2. **Risks, Bugs & Edge Cases**\n"
        "3. **Missing Checks, Files or Tests**\n"
        "4. **Concrete Plan Improvements** (actionable bullets the local LLM should apply before Act mode)"
    )
    proj_hdr = f"Project: {project_name}" + (f" ({project_type})" if project_type else "") if project_name else "Project: (unspecified)"
    usr_p = (
        f"{proj_hdr}\n\n"
        f"## User Task / Request\n{user_request or '(not captured)'}\n\n"
        f"## Proposed Plan / Outline from Local LLM\n{plan_outline}\n\n"
        "Review this outline critically before I switch from Plan mode to Act mode."
    )
    return sys_p, usr_p


_MOE_SIZE_RE = re.compile(r"\b(\d+)\s*[xX]\s*(\d+(?:\.\d+)?)\s*[bB]\b")
_PARAM_SIZE_RE = re.compile(r"(?<![a-zA-Z0-9])(\d+(?:\.\d+)?)\s*[bB]\b")
_QUANT_BITS_RE = re.compile(r"\b(?:(bf16|fp16|f16)|q(\d+))\b", re.IGNORECASE)
_VER_NUM_RE = re.compile(r"(?:^|[-_\s/])v?(\d+(?:\.\d+)?)(?=$|[-_\s/:])")
_CLOUD_HOST_HINTS = (
    "api.openai.com", "generativelanguage.googleapis.com", "api.anthropic.com",
    "api.deepseek.com", "api.mistral.ai", "api.groq.com", "openrouter.ai", "api.x.ai",
)


def _is_cloud_verification_slot(slot: dict[str, Any]) -> bool:
    tier = str(slot.get("tier") or "").strip().lower()
    prov = str(slot.get("provider") or "").strip().lower()
    url = str(slot.get("base_url") or "").strip().lower()
    return (
        tier == "cloud"
        or prov in ("gemini", "anthropic", "xai")
        or any(h in url for h in _CLOUD_HOST_HINTS)
    )


def _is_lan_verification_slot(slot: dict[str, Any]) -> bool:
    if _is_cloud_verification_slot(slot):
        return False
    tier = str(slot.get("tier") or "").strip().lower()
    if tier == "lan":
        return True
    if tier == "local":
        return False
    url = str(slot.get("base_url") or "").strip().lower()
    if not url:
        return False
    return not any(h in url for h in ("127.0.0.1", "localhost", "[::1]"))


def estimate_model_param_billions(model_text: str) -> float:
    """Estimate total model parameter count in billions (e.g. '8x22b' -> 176.0, '35B-A3B' -> 35.0, '70b' -> 70.0)."""
    txt = str(model_text or "").strip()
    if not txt:
        return 0.0
    best = 0.0
    for m in _MOE_SIZE_RE.finditer(txt):
        best = max(best, float(m.group(1)) * float(m.group(2)))
    for m in _PARAM_SIZE_RE.finditer(txt):
        start = m.start()
        if start > 0 and txt[start - 1].lower() == "a":
            continue
        best = max(best, float(m.group(1)))
    return best


def _quant_bits_score(model_text: str) -> int:
    m = _QUANT_BITS_RE.search(str(model_text or ""))
    if not m:
        return 0
    if m.group(1):
        return 16
    try:
        return int(m.group(2))
    except (TypeError, ValueError):
        return 0


def score_cloud_model_quality(slot: dict[str, Any]) -> tuple[int, float, int, int]:
    """Rank Cloud models (higher tuple wins): capability tier, model version, context window, lower slot tiebreak."""
    mdl = str(slot.get("model") or "").strip().lower()
    light_tokens = ("flash", "haiku", "mini", "lite", "nano", "small", "instant", "fast")
    flagship_tokens = ("opus", "ultra", "o3", "o1", "gpt-5", "pro", "reasoning", "r1", "4.5", "gemini-4")
    strong_tokens = ("sonnet", "gpt-4o", "gpt-4", "gemini-3", "gemini-2.5", "claude-4", "claude-3.5", "deepseek-v3", "deepseek-chat", "large", "grok-4", "grok-3")
    if any(t in mdl for t in light_tokens) and not any(t in mdl for t in ("pro", "opus", "ultra")):
        tier_rank = 2
    elif any(t in mdl for t in flagship_tokens):
        tier_rank = 5
    elif any(t in mdl for t in strong_tokens):
        tier_rank = 4
    elif mdl:
        tier_rank = 3
    else:
        tier_rank = 1
    ver = 0.0
    for vm in _VER_NUM_RE.finditer(mdl):
        try:
            v = float(vm.group(1))
            if v < 100.0:
                ver = max(ver, v)
        except ValueError:
            pass
    ctx = int(slot.get("context_window") or 0)
    snum = int(slot.get("slot") or 99)
    return (tier_rank, ver, ctx, -snum)


def select_plan_verification_slot(
    slots: list[dict[str, Any]],
    health_mode_fn: Callable[[int], str],
) -> dict[str, Any] | None:
    """Select the best online Cloud model; if none available, fall back to the largest online LAN-hosted model."""
    online: list[dict[str, Any]] = []
    for s in (slots or []):
        snum = int(s.get("slot") or 0)
        if snum <= 0 or not s.get("enabled", 1) or not str(s.get("model") or "").strip():
            continue
        if health_mode_fn(snum) == "online":
            online.append(s)
    cloud_cands = [s for s in online if _is_cloud_verification_slot(s)]
    if cloud_cands:
        return max(cloud_cands, key=score_cloud_model_quality)
    lan_cands = [s for s in online if _is_lan_verification_slot(s)]
    if lan_cands:
        return max(
            lan_cands,
            key=lambda s: (
                estimate_model_param_billions(f"{s.get('model', '')} {s.get('name', '')}"),
                _quant_bits_score(str(s.get("model") or "")),
                int(s.get("context_window") or 0),
                -int(s.get("slot") or 99),
            ),
        )
    return None


def verify_plan_with_cloud_slot(
    cloud_slot: dict[str, Any],
    user_request: str,
    plan_outline: str,
    *,
    project_name: str = "",
    project_type: str = "",
    vault_path: Path | None = None,
    data_dir: Path | None = None,
    timeout: float = 90.0,
    chat_fn: Callable[..., tuple[bool, str, dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Run a secret-guarded, low-token Cloud or LAN LLM verification of a Local LLM's Plan-mode outline."""
    if not isinstance(cloud_slot, dict) or not (cloud_slot.get("model") or "").strip():
        return {"ok": False, "error": "No configured Cloud or LAN LLM slot is available."}
    if not (plan_outline or "").strip():
        return {"ok": False, "error": "No Local LLM plan or outline was found in the active session yet."}
    is_cloud = _is_cloud_verification_slot(cloud_slot)
    if is_cloud:
        sens_lvl, sens_why = detect_payload_sensitivity(user_request or "", plan_outline or "", "")
        if sens_lvl == "strict":
            return {
                "ok": False,
                "blocked_sensitive": True,
                "error": f"Blocked sending plan to Cloud: {sens_why or 'sensitive data detected'}. Remove secrets before verifying with Cloud.",
            }
    safe_user = bk.vault.redact_secrets(user_request or "")
    safe_plan = bk.vault.redact_secrets(plan_outline or "")
    sys_p, usr_p = build_cloud_plan_verification_prompt(
        safe_user, safe_plan, project_name=project_name, project_type=project_type,
    )
    snum = int(cloud_slot.get("slot") or 3)
    sname = str(cloud_slot.get("name") or f"LLM {snum}")
    smodel = str(cloud_slot.get("model") or "").strip()
    sender = chat_fn or bk.send_direct_chat_message
    ok, txt, meta = sender(
        cloud_slot,
        usr_p,
        history=[],
        system_prompt=sys_p,
        context_window=int(cloud_slot.get("context_window") or 128000),
        max_tokens=min(4096, int(cloud_slot.get("max_tokens") or 2048)),
        timeout=timeout,
        slot_num=snum,
        vault_path=vault_path,
        data_dir=data_dir,
        web_search_enabled=False,
    )
    if not ok:
        return {
            "ok": False, "cloud_slot": snum, "cloud_name": sname, "cloud_model": smodel,
            "error": str(txt or "Cloud verification failed."), "elapsed_ms": int((meta or {}).get("duration_ms") or 0),
        }
    verdict = "REVISE"
    up_txt = (txt or "").upper()
    for cand in ("BLOCK", "REVISE", "APPROVE"):
        if re.search(rf"\b{cand}\b", up_txt[:400]):
            verdict = cand
            break
    return {
        "ok": True,
        "verdict": verdict,
        "critique": str(txt or "").strip(),
        "cloud_slot": snum,
        "cloud_name": sname,
        "cloud_model": smodel,
        "plan_hash": compute_plan_fingerprint(plan_outline),
        "elapsed_ms": int((meta or {}).get("duration_ms") or 0),
    }
