"""A simulated clock. The engine never reads the machine's wall clock."""
from __future__ import annotations

from .timeutil import normalise_utc


class SimulatedClock:
    """Holds the current simulated instant as a canonical UTC string.

    The clock only moves forward. Replaying an old batch does not move it back;
    the engine skips events it has already applied (see ``Engine.ingest``).
    """

    def __init__(self, start_utc: str | None = None):
        self._now = normalise_utc(start_utc) if start_utc else None

    def now(self) -> str:
        if self._now is None:
            raise RuntimeError("simulated clock has not been started")
        return self._now

    def peek(self) -> str | None:
        """Current instant, or None if the clock has not started."""
        return self._now

    def advance_to(self, instant_utc: str) -> str:
        target = normalise_utc(instant_utc)
        if self._now is not None and target < self._now:
            raise ValueError(f"clock cannot move backwards: {self._now} -> {target}")
        self._now = target
        return self._now
