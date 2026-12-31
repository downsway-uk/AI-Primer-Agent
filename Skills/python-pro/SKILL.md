---
name: python-pro
description: Use when building or refactoring Python 3.11+ applications requiring brevity, clarity, type safety, and defect prevention. Enforces pure/I-O separation, zero mutable globals, <=40-line flat functions, dispatch tables, frozen dataclasses/Enums/Pydantic boundary models, specific exception handling, logging, behavior-driven pytest suites, mypy, and ruff.
license: MIT
metadata:
  version: "2.0.0"
  domain: language
  triggers: Python development, refactoring, type hints, pytest, mypy, ruff, pydantic, dataclasses, Python best practices, Pythonic code
  role: specialist
  scope: implementation
  output-format: code
  upstream-docs: https://docs.python.org/3/
  baseline: "Python 3.11"
---

# Python Pro — Clarity, Brevity & Defect Prevention

Follow these rules strictly when writing or refactoring any Python 3.11+ code. Prioritize clarity, minimal code volume, and defect prevention.

## 1. Architecture & State
- **Separate pure logic from I/O:** Keep business rules and transformations in pure functions (data in, data out). Isolate all side effects (DB, network, filesystem, API, UI) at the outer edges.
- **No mutable global state:** Pass dependencies (clients, configs, repositories) explicitly as function or constructor arguments.
- **Favor composition over inheritance:** Use flat functions and small composed classes. Avoid deep inheritance hierarchies.
- **Organize by domain:** Group code by feature/domain (e.g., `storage.py`, `llm.py`, `workspace.py`). Never create catch-all `utils.py` or `helpers.py` facades.

## 2. Control Flow & Minimal Code Volume
- **Flatten nesting:** Use guard clauses with early `return` or `raise` at the top of functions. Keep indentation to a maximum of 2–3 levels.
- **Replace branching with data:** Use dictionary dispatch tables or `match` statements instead of long `if/elif/else` chains.
- **No boolean flag soup:** Do not write functions with 3+ boolean parameters. Replace interacting flags with a single `Enum` or `Literal`.
- **Keep functions small:** Limit functions to a single responsibility (~30–40 lines max).
- **Rule of Three:** Do not create premature abstractions for single-use code. Extract a shared helper only when logic is duplicated a third time.
- **Zero dead code:** Never leave commented-out code, unused imports, unused parameters, or speculative "just in case" abstractions.

## 3. Typing & Data Modeling
- **Type-hint all signatures:** Annotate every parameter and return type using modern syntax (`list[str]`, `dict[str, int]`, `str | None`). Code must pass `mypy` or `Pyright` with no errors.
- **Make invalid states unrepresentable:** Use `@dataclass(frozen=True, slots=True)`, `Enum`, `Literal`, and union types instead of unstructured dictionaries.
- **Validate at boundaries:** Parse and validate all external input (APIs, files, env vars, user input) into Pydantic models at the system edge. Trust internal types once validated.

## 4. Python Idioms
- **Use the standard library first:** Prefer `pathlib.Path` over `os.path`, and use `collections`, `itertools`, `functools`, and `set` instead of custom loops.
- **Prefer declarative syntax:** Use comprehensions for simple transformations and generators for large datasets.
- **Always use context managers (`with`):** Manage all files, locks, and network/DB connections with `with` blocks.
- **No mutable default arguments:** Never use `[]` or `{}` as default parameter values; default to `None` and initialize inside the function.

## 5. Error Handling & Logging
- **Fail fast:** Validate preconditions immediately and raise specific, descriptive exceptions.
- **Catch specific exceptions only:** Never use bare `except:` or broad `except Exception:` (especially never silent `except Exception: pass`) except at top-level application boundaries with explicit logging.
- **Use `logging`, not `print`:** Emit structured logs with appropriate levels (`DEBUG`, `INFO`, `WARNING`, `ERROR`).

## 6. Testing & Tooling
- **Test behavior, not implementation:** Write concise `pytest` tests asserting public outputs and state changes (avoid reaching into private `_attr` internals). Use `@pytest.mark.parametrize` for edge cases.
- **Format and lint:** Run `ruff check`, `ruff format --check`, `mypy`, and `pytest` before completing any Python change.

## Core Workflow
1. **Model the domain first:** Define frozen dataclasses / Enums / Pydantic boundary schemas before writing functions.
2. **Write small pure functions + thin I/O edges:** Keep each function ≤40 lines, nesting ≤3, zero mutable globals.
3. **Validate before finishing:** Run `ruff check`, `mypy`, and `pytest` to 0 errors / 100% pass.


### Async pattern
```python
import asyncio
import httpx

async def fetch_all(urls: list[str]) -> list[bytes]:
    """Fetch multiple URLs concurrently."""
    async with httpx.AsyncClient() as client:
        tasks = [client.get(url) for url in urls]
        responses = await asyncio.gather(*tasks)
        return [r.content for r in responses]
```

### pytest fixture and parametrize
```python
import pytest
from pathlib import Path

@pytest.fixture
def config_file(tmp_path: Path) -> Path:
    cfg = tmp_path / "config.txt"
    cfg.write_text("host=localhost\nport=8080\n")
    return cfg

@pytest.mark.parametrize("port,valid", [(8080, True), (0, False), (99999, False)])
def test_app_config_port_validation(port: int, valid: bool) -> None:
    if valid:
        AppConfig(host="localhost", port=port)
    else:
        with pytest.raises(ValueError):
            AppConfig(host="localhost", port=port)
```

### mypy strict configuration (pyproject.toml)
```toml
[tool.mypy]
python_version = "3.11"
strict = true
warn_return_any = true
warn_unused_configs = true
disallow_untyped_defs = true
```

Clean `mypy --strict` output looks like:
```
Success: no issues found in 12 source files
```
Any reported error (e.g., `error: Function is missing a return type annotation`) must be resolved before the implementation is considered complete.

## Output Templates

When implementing Python features, provide:
1. Module file with complete type hints
2. Test file with pytest fixtures
3. Type checking confirmation (mypy --strict passes)
4. Brief explanation of Pythonic patterns used

## Knowledge Reference

Python 3.11+, typing module, mypy, pytest, black, ruff, dataclasses, async/await, asyncio, pathlib, functools, itertools, Poetry, Pydantic, contextlib, collections.abc, Protocol

Maintained by [@jeffallan](https://github.com/jeffallan), Principal Consultant at [Synergetic Solutions](https://synergetic.solutions)

[Documentation](https://jeffallan.github.io/claude-skills/skills/language/python-pro/)
