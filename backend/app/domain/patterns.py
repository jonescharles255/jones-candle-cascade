"""Deterministic candlestick pattern library.

Detection only ever sees completed candles (the engine feeds candles after their
close time). Each pattern has a documented mathematical definition in
docs/ENGINE_CONTRACT.md.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..config import PATTERN_PARAMS, PatternParams
from .candles import Candle


@dataclass(frozen=True)
class PatternInfo:
    name: str
    label: str
    direction: str  # "bullish" | "bearish" | "neutral"
    candles: int    # number of completed candles used by the pattern
    description: str


PATTERNS: dict[str, PatternInfo] = {
    "bullish_engulfing": PatternInfo(
        "bullish_engulfing", "Bullish Engulfing", "bullish", 2,
        "Bearish candle followed by a bullish candle whose real body engulfs the previous real body.",
    ),
    "bearish_engulfing": PatternInfo(
        "bearish_engulfing", "Bearish Engulfing", "bearish", 2,
        "Bullish candle followed by a bearish candle whose real body engulfs the previous real body.",
    ),
    "hammer": PatternInfo(
        "hammer", "Hammer", "bullish", 1,
        "Bullish candle with a small body (<=35% of range), lower wick >=2x body and upper wick <=25% of range.",
    ),
    "shooting_star": PatternInfo(
        "shooting_star", "Shooting Star", "bearish", 1,
        "Bearish candle with a small body (<=35% of range), upper wick >=2x body and lower wick <=25% of range.",
    ),
    "bullish_pin_bar": PatternInfo(
        "bullish_pin_bar", "Bullish Pin Bar", "bullish", 1,
        "Bullish candle with body <=35% of range, lower wick >=50% of range and >=2x body, upper wick <=15% of range.",
    ),
    "bearish_pin_bar": PatternInfo(
        "bearish_pin_bar", "Bearish Pin Bar", "bearish", 1,
        "Bearish candle with body <=35% of range, upper wick >=50% of range and >=2x body, lower wick <=15% of range.",
    ),
    "doji": PatternInfo(
        "doji", "Doji", "neutral", 1,
        "Body <=10% of the high-low range. Neutral: not usable as a directional layer.",
    ),
}


def _body(c: Candle) -> float:
    return abs(c.close - c.open)


def _range(c: Candle) -> float:
    return c.high - c.low


def _upper_wick(c: Candle) -> float:
    return c.high - max(c.open, c.close)


def _lower_wick(c: Candle) -> float:
    return min(c.open, c.close) - c.low


def _is_bullish(c: Candle) -> bool:
    return c.close > c.open


def _is_bearish(c: Candle) -> bool:
    return c.close < c.open


def _bullish_engulfing(prev: Candle, cur: Candle, p: PatternParams) -> bool:
    if not (_is_bearish(prev) and _is_bullish(cur)):
        return False
    tol = p.engulf_tolerance
    return (
        cur.open <= prev.close + tol
        and cur.close >= prev.open - tol
        and _body(cur) >= _body(prev) - tol
    )


def _bearish_engulfing(prev: Candle, cur: Candle, p: PatternParams) -> bool:
    if not (_is_bullish(prev) and _is_bearish(cur)):
        return False
    tol = p.engulf_tolerance
    return (
        cur.open >= prev.close - tol
        and cur.close <= prev.open + tol
        and _body(cur) >= _body(prev) - tol
    )


def _hammer(cur: Candle, p: PatternParams) -> bool:
    r, b = _range(cur), _body(cur)
    if r <= 0 or b <= 0 or not _is_bullish(cur):
        return False
    return (
        b <= p.hammer_body_ratio * r
        and _lower_wick(cur) >= p.hammer_lower_wick_mult * b
        and _upper_wick(cur) <= p.hammer_upper_wick_ratio * r
    )


def _shooting_star(cur: Candle, p: PatternParams) -> bool:
    r, b = _range(cur), _body(cur)
    if r <= 0 or b <= 0 or not _is_bearish(cur):
        return False
    return (
        b <= p.shooting_body_ratio * r
        and _upper_wick(cur) >= p.shooting_upper_wick_mult * b
        and _lower_wick(cur) <= p.shooting_lower_wick_ratio * r
    )


def _bullish_pin_bar(cur: Candle, p: PatternParams) -> bool:
    r, b = _range(cur), _body(cur)
    if r <= 0 or b <= 0 or not _is_bullish(cur):
        return False
    return (
        b <= p.pin_body_ratio * r
        and _lower_wick(cur) >= p.pin_wick_body_mult * b
        and _lower_wick(cur) >= p.pin_dominant_wick_ratio * r
        and _upper_wick(cur) <= p.pin_opposite_wick_ratio * r
    )


def _bearish_pin_bar(cur: Candle, p: PatternParams) -> bool:
    r, b = _range(cur), _body(cur)
    if r <= 0 or b <= 0 or not _is_bearish(cur):
        return False
    return (
        b <= p.pin_body_ratio * r
        and _upper_wick(cur) >= p.pin_wick_body_mult * b
        and _upper_wick(cur) >= p.pin_dominant_wick_ratio * r
        and _lower_wick(cur) <= p.pin_opposite_wick_ratio * r
    )


def _doji(cur: Candle, p: PatternParams) -> bool:
    r = _range(cur)
    if r <= 0:
        return False
    return _body(cur) <= p.doji_body_ratio * r


def detect_pattern(
    candles: list[Candle] | tuple[Candle, ...],
    index: int,
    name: str,
    params: PatternParams | None = None,
) -> bool:
    """Return True when ``candles[index]`` completes ``name``.

    ``candles`` must contain completed candles in chronological order.
    """
    if name not in PATTERNS:
        raise ValueError(f"Unknown pattern: {name}")
    if index < 0 or index >= len(candles):
        return False
    info = PATTERNS[name]
    if index + 1 < info.candles:
        return False
    p = params or PATTERN_PARAMS
    cur = candles[index]
    if name in ("bullish_engulfing", "bearish_engulfing"):
        prev = candles[index - 1]
        return _bullish_engulfing(prev, cur, p) if name == "bullish_engulfing" else _bearish_engulfing(prev, cur, p)
    if name == "hammer":
        return _hammer(cur, p)
    if name == "shooting_star":
        return _shooting_star(cur, p)
    if name == "bullish_pin_bar":
        return _bullish_pin_bar(cur, p)
    if name == "bearish_pin_bar":
        return _bearish_pin_bar(cur, p)
    if name == "doji":
        return _doji(cur, p)
    raise AssertionError(f"Unhandled pattern: {name}")


def pattern_stop_loss(
    candles: list[Candle] | tuple[Candle, ...],
    index: int,
    name: str,
    direction: str,
) -> float:
    """Stop-loss from the full structure (including wicks) of the pattern candles."""
    if name not in PATTERNS:
        raise ValueError(f"Unknown pattern: {name}")
    info = PATTERNS[name]
    if index + 1 < info.candles:
        raise ValueError("Not enough candles to compute pattern stop-loss")
    if direction not in ("bullish", "bearish"):
        raise ValueError("Direction must be bullish or bearish")
    segment = candles[index - info.candles + 1: index + 1]
    if direction == "bullish":
        return min(c.low for c in segment)
    return max(c.high for c in segment)


def validate_pattern_for_direction(name: str, direction: str) -> None:
    if name not in PATTERNS:
        raise ValueError(f"Unknown pattern: {name}")
    if direction not in ("bullish", "bearish"):
        raise ValueError("Direction must be bullish or bearish")
    info = PATTERNS[name]
    if info.direction == "neutral":
        raise ValueError(f"Pattern {name} is neutral and cannot be used as a directional layer")
    if info.direction != direction:
        raise ValueError(f"Pattern {name} is {info.direction}; strategy direction is {direction}")
