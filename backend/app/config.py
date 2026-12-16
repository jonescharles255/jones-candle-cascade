"""Engine constants and configurable pattern thresholds.

All timestamps are UTC epoch seconds at the candle OPEN time.
"""
from __future__ import annotations

from dataclasses import dataclass

TIMEFRAMES: dict[str, int] = {
    "M5": 5 * 60,
    "M15": 15 * 60,
    "M30": 30 * 60,
    "H1": 60 * 60,
    "H4": 4 * 60 * 60,
    "D1": 24 * 60 * 60,
}

# Ascending order from lowest to highest timeframe.
TIMEFRAME_ORDER: list[str] = ["M5", "M15", "M30", "H1", "H4", "D1"]


@dataclass(frozen=True)
class PatternParams:
    """Exact, documented thresholds for candlestick detection."""

    doji_body_ratio: float = 0.10          # body <= 10% of high-low range
    pin_body_ratio: float = 0.35           # body <= 35% of range
    pin_wick_body_mult: float = 2.0        # dominant wick >= 2x body
    pin_dominant_wick_ratio: float = 0.50  # dominant wick >= 50% of range
    pin_opposite_wick_ratio: float = 0.15  # opposite wick <= 15% of range
    hammer_body_ratio: float = 0.35
    hammer_lower_wick_mult: float = 2.0
    hammer_upper_wick_ratio: float = 0.25
    shooting_body_ratio: float = 0.35
    shooting_upper_wick_mult: float = 2.0
    shooting_lower_wick_ratio: float = 0.25
    engulf_tolerance: float = 1e-9


PATTERN_PARAMS = PatternParams()

# Starter instrument: EUR/USD quoted in USD.
SYMBOL_SPECS: dict[str, dict[str, object]] = {
    "EURUSD": {
        "pip_size": 0.0001,
        "account_currency": "USD",
        "quote_currency": "USD",
        "base_currency": "EUR",
    },
}
