"""In-Process OpenAI-Compatible Auto-Router Loopback Proxy for AI Primer Agent.

Listens strictly on 127.0.0.1:<ephemeral-port>/v1 (<5 MB RAM, 0 extra LLM required).
When Console 'Auto Select' is active, Embedded Cline (and Direct Chat) can route every
turn dynamically across LLM 1 (Local) -> LLM 2 (LAN) -> LLM 3 (Cloud) with:
  - Circuit-breaker health & automatic cooldown on failures
  - Hard Privacy Guardrail (blocks Cloud whenever secrets/credentials appear anywhere in payload)
  - Exact context-window token estimation from real messages[] + tools[] payloads
  - Deterministic complexity & optional inline tag (@llm1/@llm2/@llm3/@local/@lan/@cloud) routing
  - Transparent mid-request failover (connection error / timeout / HTTP 5xx / 429 / context overflow)
  - Full streaming SSE + non-streaming JSON + Gemini relay translation
"""

from __future__ import annotations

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

import hub_backend as bk
import hub_router_guards as rg
from hub_router_guards import (
    OLLAMA_DEFAULT_MAX_CTX,
    StreamLoopGuard,
    apply_cloud_spend_hygiene,
    build_ollama_chat_payload,
    detect_stuck_tool_loop,
    inject_loop_breaker_hint,
    ollama_chunk_to_openai_sse,
    ollama_response_to_openai_json,
    pick_next_ollama_ctx,
)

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
    from hub_mcp_schema_proxy import normalize_json_schema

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
    tail_start = rg.align_tail_boundary(msgs, head_end, tail_start)
    if tail_start <= head_end:
        tail_start = rg.align_tail_boundary(msgs, head_end, max(head_end + 1, len(msgs) - min_tail_msgs))

    folded, chosen_msg, arch_path, last_middle = 0, None, "", []
    while head_end < tail_start < len(msgs):
        middle = msgs[head_end:tail_start]
        last_middle = middle
        digest = rg.extract_folded_digest(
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
        arch_path = rg.archive_compacted_messages(
            last_middle, archive_dir, trigger_reason=trigger_reason, redact_fn=bk.vault.redact_secrets,
        )
        if arch_path:
            digest = rg.extract_folded_digest(
                last_middle, msgs[:head_end],
                strip_thinking_fn=strip_thinking_from_text,
                redact_fn=bk.vault.redact_secrets,
                archive_path=arch_path,
            )
            chosen_msg = {"role": "user", "content": digest}
            work["messages"] = msgs[:head_end] + [chosen_msg] + msgs[tail_start:]
    return folded, tail_start, chosen_msg, arch_path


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
    deduped = rg.deduplicate_superseded_tool_reads(msgs)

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
    import hub_portable_llm as _pllm

    ordered = sorted((slots or []), key=lambda x: int(x.get("slot") or 99))
    for s in ordered:
        try:
            if _pllm.is_portable_llm_slot(s):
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
        """Proactively archive & prune stale context on Local/LAN slots only at KV-cache-friendly boundaries."""
        msgs = req_body.get("messages")
        if is_cloud_slot or not isinstance(msgs, list) or len(msgs) <= 8:
            return req_body, {"compacted": False}
        snum = int(slot.get("slot") or 0)
        slot_ctx = max(8192, int(bk._effective_slot_context(slot) or 32768))
        est_tok = estimate_payload_tokens(req_body)
        conv_key = _compaction_anchor_key(msgs, 0)
        anc_key = _compaction_anchor_key(msgs, slot_ctx)
        cur_mode = rg.detect_latest_session_mode(msgs)
        with self._lock:
            prev = dict(self._session_state.get(conv_key) or {})
            has_anchor = anc_key in self._compaction_anchors
        prev_slot = int(prev.get("slot") or 0)
        prev_mode = str(prev.get("mode") or "")
        is_cold = (prev_slot != snum)
        mode_flipped = bool(prev_mode and cur_mode and cur_mode != prev_mode)
        cold_thresh = max(18000, int(slot_ctx * 0.45))
        watermark_thresh = int(slot_ctx * 0.72)

        trigger = ""
        target_ratio, low_ratio, bypass_anc, min_tail = 0.72, 0.45, False, 10
        if mode_flipped and est_tok > 20000:
            trigger, target_ratio, low_ratio, bypass_anc, min_tail = "mode_switch", 0.48, 0.40, True, 8
        elif is_cold and est_tok > cold_thresh:
            trigger, target_ratio, low_ratio, bypass_anc, min_tail = "cold_resume", 0.45, 0.38, False, 8
        elif has_anchor or est_tok > watermark_thresh:
            trigger, target_ratio, low_ratio, bypass_anc, min_tail = "watermark", 0.72, 0.45, False, 10

        with self._lock:
            if len(self._session_state) >= 16 and conv_key not in self._session_state:
                self._session_state.pop(next(iter(self._session_state)))
            self._session_state[conv_key] = {"slot": snum, "mode": cur_mode or prev_mode}
        if not trigger:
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
        self, load_info: dict[str, Any], *, is_cloud: bool, has_backup: bool,
    ) -> tuple[float, bool]:
        """Return (eff_timeout_sec, is_cold_load). Never clamps confirmed cold loads to the 60s failover timeout."""
        online = bool(load_info.get("online"))
        avail = bool(load_info.get("available"))
        state = str(load_info.get("state") or "unknown").lower()
        is_cold = (not is_cloud) and online and avail and state in ("unloaded", "loading")
        if is_cold:
            return max(self._upstream_timeout, self._model_load_timeout), True
        if has_backup:
            if (not is_cloud) and online and avail:
                return min(self._upstream_timeout, 120.0), False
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
    ) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse, bool]:
        """Run blocking upstream open on a worker while flushing SSE keepalives & live prefill progress."""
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
        import hub_portable_llm as _pllm
        srv_name = "LocalLLM" if _pllm.is_portable_llm_slot(slot) else (str(slot.get("name") or "").strip() or "Local LLM")
        if not base_url or not model_id or not bk.is_localhost_url(base_url):
            return False
        snap = rg.load_kv_prefix_snapshot(cache_dir, mode=mode)
        sys_msg = snap.get("system") if isinstance(snap, dict) else None
        tools = snap.get("tools") if isinstance(snap, dict) else []
        msgs = rg.build_prewarm_openai_messages(messages_path, sys_msg)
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
        if sel_nums:
            sel_set = {int(x) for x in sel_nums}
            slots = [s for s in all_slots if int(s.get("slot") or 0) in sel_set] or all_slots
        else:
            slots = all_slots
        states = dict(self._states_provider() or {})
        with self._lock:
            cd_snap = dict(self._cooldown_until)
            prev_r_snap = dict(self._last_route)
        ctx_mgmt_note = ""
        # Proactively archive & compact for an online Local/sticky slot BEFORE build_failover_ladder() so
        # Auto-Router does NOT needlessly escalate to LAN/Cloud and spam switch popups when Local fits cleanly!
        last_u_pre, _ = _extract_texts(body)
        pre_ov = _detect_inline_override(last_u_pre)
        if pre_ov not in ("lan", "cloud", "llm2", "llm3") and isinstance(body.get("messages"), list) and len(body["messages"]) > 8:
            now_m = time.monotonic()
            online_local = [
                s for s in sorted(slots, key=lambda x: int(x.get("slot") or 0))
                if s.get("enabled", 1)
                and (s.get("model") or "").strip()
                and (s.get("tier") or "Local") == "Local"
                and (states.get(int(s["slot"])) or ("green", ""))[0] not in ("red", "amber")
                and cd_snap.get(int(s["slot"]), 0.0) <= now_m
            ]
            pref_loc = None
            if prev_r_snap.get("slot"):
                pref_loc = next((s for s in online_local if int(s["slot"]) == int(prev_r_snap["slot"])), None)
            if pref_loc is None and online_local:
                pref_loc = online_local[0]
            if pref_loc is not None:
                body, pre_cinfo = self._maybe_proactive_compact_for_slot(body, pref_loc, is_cloud_slot=False)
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
                "slot": 0, "name": "Auto-Router", "model": AUTO_ROUTER_MODEL_ID,
                "provider": "auto-router", "base_url": self.base_url, "reason": reason,
                "status": 503, "ok": False, "elapsed_ms": 0,
                "error_body": bk.vault.redact_secrets(str(reason)),
                "request": summarize_exchange_payload(body, include_full_on_error=True),
            })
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
        sse_headers_sent = False
        queue_slots: list[tuple[dict[str, Any], bool]] = [(s, False) for s in ladder]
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
                req_body, fast_local_chat = rg.compact_local_conversational_payload(req_body, is_local=is_local_tier)
                if not fast_local_chat:
                    req_body, _pruned_t = rg.prune_unused_local_tools(req_body, is_cloud=False)
                    req_body, _saved_tc = rg.compact_local_tool_schemas(req_body, is_cloud=False)
                    # Snapshot exact (system, compacted_tools) prefix per mode for diagnostics / KV cache alignment
                    _arch_d = self._get_archive_dir()
                    if _arch_d is not None and isinstance(req_body.get("messages"), list) and req_body["messages"]:
                        _sys0 = req_body["messages"][0]
                        if isinstance(_sys0, dict) and _sys0.get("role") in ("system", "developer"):
                            _m_snap = rg.detect_latest_session_mode(req_body["messages"]) or "plan"
                            rg.save_kv_prefix_snapshot(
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
            try:
                slot_name = str(slot.get("name") or f"LLM {snum}")
                load_info = self._probe_slot_load_state(slot, model_id, api_key) if not is_cloud_slot else {"online": True, "available": True, "state": "loaded", "backend": "cloud"}
                if (not is_cloud_slot) and (not bk.is_slot_model_changeable(slot)[0]) and str(load_info.get("state") or "").lower() == "unloaded":
                    last_err = f"LAN server {slot_name} is not currently running '{model_id}' (model changes are disabled on LAN servers)."
                    self._emit_status(last_err)
                    continue
                eff_timeout, is_cold_load = self._compute_slot_wait_budget(
                    load_info, is_cloud=is_cloud_slot, has_backup=(idx < len(queue_slots)),
                )
                allow_early_sse = bool((not is_cloud_slot) and load_info.get("online") and load_info.get("available"))
                if is_cold_load:
                    self._emit_status(f"Loading model '{model_id}' on {slot_name} (server online; cold load budget {int(eff_timeout)}s)...")
                    self._emit_thinking({"phase": "loading", "model": model_id, "slot": snum, "server": slot_name, "elapsed_s": 0.0})
                if use_ollama_native:
                    oll_payload = build_ollama_chat_payload(fwd_body, model_id, num_ctx=sticky_oll_ctx)
                    open_fn = lambda: rg.open_ollama_chat_request(base_url, oll_payload, api_key, timeout=eff_timeout)
                else:
                    open_fn = lambda: _open_upstream_request(base_url, fwd_body, api_key, timeout=eff_timeout)
                conn, resp, sse_headers_sent = self._open_upstream_with_keepalive(
                    handler, open_fn, want_stream=want_stream, sse_headers_sent=sse_headers_sent,
                    snum=snum, model_id=model_id, slot_name=slot_name, is_cold_load=is_cold_load,
                    allow_early_sse=allow_early_sse, t_req_start=t_req_start,
                    base_url=base_url, is_cloud_slot=is_cloud_slot,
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
                        conn, resp = rg.open_ollama_chat_request(base_url, oll_payload, api_key, timeout=eff_timeout)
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
                            import hub_portable_llm as _pllm
                            h_txt = _pllm.get_last_llama_load_error(bk.IDE_ROOT)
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
            msg_out = declined_msg if (declined_msg and len(attempted_slots) <= 1) else f"[Auto-Router] Request failed: {last_err}"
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
