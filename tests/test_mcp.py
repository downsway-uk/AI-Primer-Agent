"""Behavior-driven unit tests for the unified MCP transport & schema normalizer."""

from __future__ import annotations

import io
import json
from typing import Any

import pytest

import mcp


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ({"type": "object"}, {"type": "object", "properties": {}}),
        (
            {"type": "object", "properties": {"nested": {"type": "object"}}},
            {"type": "object", "properties": {"nested": {"type": "object", "properties": {}}}},
        ),
        (
            {"type": "array", "items": {"type": "object"}},
            {"type": "array", "items": {"type": "object", "properties": {}}},
        ),
        (
            {"anyOf": [{"type": "object"}, {"type": "null"}]},
            {"anyOf": [{"type": "object", "properties": {}}, {"type": "null"}]},
        ),
        ("not-a-dict", "not-a-dict"),
    ],
)
def test_normalize_json_schema_ensures_object_properties(raw: Any, expected: Any) -> None:
    assert mcp.normalize_json_schema(raw) == expected


def test_normalize_mcp_response_line_patches_tools_list_only() -> None:
    line = json.dumps({
        "jsonrpc": "2.0",
        "id": 1,
        "result": {"tools": [{"name": "step_in", "inputSchema": {"type": "object"}}]},
    }).encode("utf-8") + b"\n"
    patched = json.loads(mcp.normalize_mcp_response_line(line).decode("utf-8"))
    assert patched["result"]["tools"][0]["inputSchema"] == {"type": "object", "properties": {}}

    passthrough = b'{"jsonrpc":"2.0","id":2,"result":{"ok":true}}\n'
    assert mcp.normalize_mcp_response_line(passthrough) == passthrough


def test_serve_stdio_handles_initialize_list_call_and_errors() -> None:
    tools = [{"name": "echo", "description": "Echo input", "inputSchema": {"type": "object", "properties": {}}}]

    def _dispatch(name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "echo":
            return {"ok": True, "text": f"echo:{args.get('msg', '')}"}
        return {"ok": False, "text": f"unknown:{name}"}

    requests = "\n".join([
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize"}),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
        json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "echo", "arguments": {"msg": "hi"}}}),
        json.dumps({"jsonrpc": "2.0", "id": 4, "method": "unknown/method"}),
    ]) + "\n"
    out = io.StringIO()
    rc = mcp.serve_stdio(
        mcp.MCPServerConfig(server_name="test-mcp", version="1.2.3", strict_methods=True),
        lambda: tools,
        _dispatch,
        in_stream=io.StringIO(requests),
        out_stream=out,
    )
    assert rc == 0
    responses = [json.loads(line) for line in out.getvalue().strip().splitlines()]
    assert len(responses) == 4
    assert responses[0]["result"]["serverInfo"] == {"name": "test-mcp", "version": "1.2.3"}
    assert responses[1]["result"]["tools"] == tools
    assert responses[2]["result"] == {"content": [{"type": "text", "text": "echo:hi"}], "isError": False}
    assert responses[3]["error"]["code"] == -32601
