"""Swarm trace: one aggregated row per (agent, tool) with latency, status, mode and optional token counts."""
import time
from collections.abc import Callable


class Trace:
    """Collects per-tool timings. Rows are aggregated so a loop of 20 dispatches stays one readable line."""

    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], dict] = {}

    def add(self, agent: str, tool: str, latency_ms: float, status: str = "ok", mode: str = "fallback",
            tokens_in: int | None = None, tokens_out: int | None = None) -> None:
        row = self.rows.setdefault((agent, tool), {"agent": agent, "tool": tool, "latency_ms": 0, "status": status,
                                                   "mode": mode, "calls": 0})
        row["latency_ms"] = round(row["latency_ms"] + latency_ms)
        row["calls"] += 1
        if status != "ok":
            row["status"] = status
        for key, val in (("tokens_in", tokens_in), ("tokens_out", tokens_out)):
            if val:
                row[key] = row.get(key, 0) + int(val)

    def timed(self, agent: str, tool: str, fn: Callable, *args, mode: str = "fallback", **kwargs):
        """Call fn and record how long it took; an exception is recorded as status=error and re-raised."""
        t0 = time.perf_counter()
        try:
            out = fn(*args, **kwargs)
        except Exception:
            self.add(agent, tool, (time.perf_counter() - t0) * 1000, "error", mode)
            raise
        self.add(agent, tool, (time.perf_counter() - t0) * 1000, "ok", mode)
        return out

    def mark(self, status: str) -> None:
        """Relabel every row, e.g. 'fallback' after the swarm failed."""
        for row in self.rows.values():
            row["status"] = status

    def as_list(self) -> list[dict]:
        return list(self.rows.values())
