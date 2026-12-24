"""Lightweight dev/test-only execution profiler (excluded from AI_Primer_Agent.exe).

Uses `pyinstrument` (statistical call-stack sampler, ~1 ms interval) when installed
in the developer Python environment, falling back seamlessly to stdlib `cProfile`.
Never imported by runtime application modules -> 0 bytes `.exe` bloat, 0% user overhead.
"""

from __future__ import annotations

import cProfile
import io
import pstats
import time
from pathlib import Path
from typing import Any


def active_backend() -> str:
    """Return 'pyinstrument' if installed in the dev/test environment, else 'cprofile'."""
    try:
        import pyinstrument  # noqa: F401
        return "pyinstrument"
    except ImportError:
        return "cprofile"


_ACTIVE_PROFILER_DEPTH = 0


class ProfileSession:
    """Context manager profiling a code block with wall-clock budget verification (re-entrant safe)."""

    def __init__(self, label: str, *, budget_ms: float | None = None, enabled: bool = True) -> None:
        self.label = str(label)
        self.budget_ms = float(budget_ms) if budget_ms is not None else None
        self.enabled = bool(enabled)
        self.backend = active_backend() if self.enabled else "disabled"
        self.elapsed_ms: float = 0.0
        self._t0: float = 0.0
        self._prof: Any = None
        self._owns_profiler: bool = False

    def __enter__(self) -> "ProfileSession":
        global _ACTIVE_PROFILER_DEPTH
        self._t0 = time.perf_counter()
        if not self.enabled:
            return self
        if _ACTIVE_PROFILER_DEPTH > 0:
            # Outer profiler is already sampling this thread; still measure elapsed_ms & enforce budget cleanly.
            self._owns_profiler = False
            return self
        if self.backend == "pyinstrument":
            import pyinstrument
            self._prof = pyinstrument.Profiler(interval=0.001)
            self._prof.start()
        else:
            self._prof = cProfile.Profile()
            self._prof.enable()
        self._owns_profiler = True
        _ACTIVE_PROFILER_DEPTH += 1
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        global _ACTIVE_PROFILER_DEPTH
        self.elapsed_ms = (time.perf_counter() - self._t0) * 1000.0
        if self._owns_profiler and self._prof is not None:
            try:
                if self.backend == "pyinstrument":
                    self._prof.stop()
                else:
                    self._prof.disable()
            except Exception:
                pass
            finally:
                _ACTIVE_PROFILER_DEPTH = max(0, _ACTIVE_PROFILER_DEPTH - 1)
                self._owns_profiler = False

    def summary_text(self, max_lines: int = 18) -> str:
        """Return a concise hotspot table for terminal diagnostics."""
        if self._prof is None:
            return f"[{self.label}] {self.elapsed_ms:.1f} ms (profiler disabled)"
        if self.backend == "pyinstrument":
            try:
                txt = self._prof.output_text(unicode=False, color=False, show_all=False)
                lines = [ln for ln in txt.splitlines() if ln.strip()][:max_lines]
                return "\n".join(lines)
            except Exception as ex:
                return f"[{self.label}] {self.elapsed_ms:.1f} ms (pyinstrument render error: {ex})"
        buf = io.StringIO()
        pstats.Stats(self._prof, stream=buf).sort_stats("cumulative").print_stats(max_lines)
        return buf.getvalue().strip()

    def write_html(self, path: Path) -> Path | None:
        """Write an interactive HTML call-tree report (pyinstrument) or text fallback."""
        if self._prof is None:
            return None
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        if self.backend == "pyinstrument":
            out.write_text(self._prof.output_html(), encoding="utf-8")
        else:
            out.write_text(f"<pre>{self.summary_text(40)}</pre>", encoding="utf-8")
        return out

    def assert_within_budget(self) -> None:
        """Raise AssertionError with top profiling hotspots if elapsed_ms exceeds budget_ms."""
        if self.budget_ms is not None and self.elapsed_ms > self.budget_ms:
            raise AssertionError(
                f"{self.label} exceeded performance budget: {self.elapsed_ms:.1f} ms > {self.budget_ms:.1f} ms\n"
                f"{self.summary_text(16)}"
            )
