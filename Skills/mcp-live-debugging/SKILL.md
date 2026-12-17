---
name: mcp-live-debugging
description: Interactive live debugging workflows using the pre-installed mcp-debugger (Python, JavaScript/TypeScript, C/C++, .NET/C#, Go, Rust, Java), xdebug (PHP and WordPress on port 9003), and chrome-devtools MCP servers. Use when setting breakpoints, stepping through execution, inspecting call stacks or variables, evaluating runtime expressions, or diagnosing tricky bugs that static code reading cannot resolve.
license: MIT
compatibility: Cline with mcp-debugger, xdebug, and chrome-devtools MCP servers configured.
metadata:
  author: Ai Agent Assistant
  version: "1.0.0"
  domain: debugging
---

# MCP Live Interactive Debugging

Use the workspace's live debugger MCP tools instead of adding throwaway `print()`/`var_dump()`/`console.log()` statements whenever runtime state, branching, or exception origin is unclear.

## Tool Selection Matrix

| Stack / Target | MCP Server | Notes |
| :--- | :--- | :--- |
| **Python, JS/TS, C/C++, .NET (C#/VB.NET), Go, Rust, Java, Ruby, Dart** | `mcp-debugger` | DAP-based multi-language debugger (`create_debug_session`, `set_breakpoint`, `start_debugging`, `get_stack_trace`, `get_local_variables`, `evaluate_expression`). |
| **PHP & WordPress (XAMPP / Apache / CLI)** | `xdebug` | DBGp listener on port `9003` (`xdebug__set_breakpoint`, `xdebug__continue`, `xdebug__get_stack_trace`, `xdebug__get_variable`, `xdebug__evaluate`, `xdebug__capture_request_context`). |
| **Frontend DOM / Console / Network / CSS / JS** | `chrome-devtools` | Headless Edge/Chrome inspection (enable Web/Browser MCP if disabled when diagnosing client-side issues). |

## Workflow 1: Multi-Language Debugging (`mcp-debugger`)
1. **Create Session:** Call `mcp-debugger__create_debug_session` with `language` (`python`, `javascript`, `cpp`, `dotnet`, `go`, `rust`, `java`, etc.).
2. **Arm Breakpoints First:** Call `mcp-debugger__set_breakpoint` preferring `statement` (text match) over brittle line numbers, or `function` for symbol entry. Use `logMessage` for non-pausing logpoints outside tight loops.
3. **Launch or Attach:**
   - For scripts: `mcp-debugger__start_debugging` (use `testRunner: "pytest"` and `testTarget` for Python pytest autopsies; `breakOnExceptions: "uncaught"` is on by default).
   - For running services: pass `port` or `processId` with `stopOnEntry: false` on live targets.
4. **Inspect State at Stop:** Call `mcp-debugger__get_stack_trace`, `mcp-debugger__get_local_variables`, and `mcp-debugger__evaluate_expression`. Use `mcp-debugger__get_output` for stdout/stderr.
5. **Step & Close:** Step with `step_over` / `step_into` / `step_out` / `continue_execution` + `wait_for_stop`. Always finish with `mcp-debugger__close_debug_session` (or `detach_from_process` for attached targets) so no orphan debuggee remains.

## Workflow 2: PHP & WordPress Debugging (`xdebug`)
1. Verify XAMPP Xdebug is configured (`xdebug.mode=debug`, `xdebug.start_with_request=trigger`, `xdebug.client_port=9003`).
2. Set pending breakpoints **before** triggering the request using `xdebug__set_breakpoint` (with full file path and optional `condition` / `hit_condition`) or `xdebug__set_exception_breakpoint`.
3. Trigger the HTTP request with `XDEBUG_TRIGGER=1` (query param, cookie, or header) or CLI with `XDEBUG_TRIGGER=1 php script.php`.
4. Inspect with `xdebug__list_sessions`, `xdebug__get_stack_trace`, `xdebug__get_variables`, `xdebug__get_variable`, `xdebug__evaluate`, and `xdebug__capture_request_context`.
5. Release cleanly with `xdebug__continue` or `xdebug__detach` / `xdebug__close_session`.

## Best Practices
- Always close debug sessions before finishing or re-running test suites.
- Pair live debugging findings with a permanent automated regression test (`pytest`, PHPUnit, `dotnet test`, or `bin\test_dev_hub.py`).
- Never leave temporary debug triggers (`XDEBUG_TRIGGER`, `WP_DEBUG_LOG`, or breakpoints) enabled on production hosts.
