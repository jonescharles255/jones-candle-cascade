"""Core candle value object."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Candle:
    """A completed OHLC candle. ``ts`` is UTC epoch seconds at candle open."""

    ts: int
    open: float
    high: float
    low: float
    close: float
    volume: float | None = None

    def validate(self) -> None:
        if self.high < self.low:
            raise ValueError(f"high {self.high} is below low {self.low}")
        if self.high < max(self.open, self.close):
            raise ValueError("high is below open/close")
        if self.low > min(self.open, self.close):
            raise ValueError("low is above open/close")
        if min(self.open, self.high, self.low, self.close) <= 0:
            raise ValueError("prices must be positive")
        if self.volume is not None and self.volume < 0:
            raise ValueError("volume must be non-negative")
