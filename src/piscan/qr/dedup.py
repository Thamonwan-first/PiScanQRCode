"""Cooldown-based scan deduplication."""

from __future__ import annotations

import time


class ScanDeduplicator:
    """Suppresses repeated scans of the exact same payload within cooldown_seconds."""

    def __init__(self, cooldown_seconds: float = 2.5) -> None:
        self._cooldown = max(0.0, cooldown_seconds)
        self._last_seen: dict[str, float] = {}

    def should_accept(self, payload: str, now: float | None = None) -> bool:
        """Return True if payload is new or past its cooldown window."""
        ts = time.monotonic() if now is None else now
        prev = self._last_seen.get(payload)
        if prev is not None and (ts - prev) < self._cooldown:
            return False

        self._last_seen[payload] = ts
        # Periodically prune stale entries so memory stays bounded
        if len(self._last_seen) > 256:
            cutoff = ts - max(self._cooldown * 2.0, 10.0)
            self._last_seen = {k: v for k, v in self._last_seen.items() if v >= cutoff}
        return True

    def reset(self) -> None:
        self._last_seen.clear()
