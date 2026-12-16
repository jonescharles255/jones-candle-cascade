"""Pattern detection and pattern stop-loss tests on crafted candles."""
from __future__ import annotations

import pytest

from app.domain.candles import Candle
from app.domain.patterns import (
    PATTERNS,
    detect_pattern,
    pattern_stop_loss,
    validate_pattern_for_direction,
)


def _c(o: float, h: float, l: float, c: float, ts: int = 0) -> Candle:
    return Candle(ts=ts, open=o, high=h, low=l, close=c)


BEARISH_PREV = _c(1.1050, 1.1060, 1.0990, 1.1000, 0)
BULLISH_CUR = _c(1.0990, 1.1070, 1.0985, 1.1060, 900)
BULLISH_PREV = _c(1.1000, 1.1060, 1.0990, 1.1050, 0)
BEARISH_CUR = _c(1.1060, 1.1070, 1.0985, 1.0990, 900)

HAMMER = _c(1.0980, 1.1030, 1.0890, 1.1020)
SHOOTING_STAR = _c(1.1020, 1.1110, 1.0970, 1.0980)
BULLISH_PIN = _c(1.1000, 1.1025, 1.0900, 1.1020)
BEARISH_PIN = _c(1.1020, 1.1120, 1.0995, 1.1000)
DOJI = _c(1.1000, 1.1030, 1.0970, 1.1002)


def test_pattern_catalog_has_required_families() -> None:
    required = {
        "bullish_engulfing",
        "bearish_engulfing",
        "hammer",
        "shooting_star",
        "bullish_pin_bar",
        "bearish_pin_bar",
        "doji",
    }
    assert required <= set(PATTERNS)
    assert PATTERNS["doji"].direction == "neutral"
    assert PATTERNS["hammer"].direction == "bullish"
    assert PATTERNS["shooting_star"].direction == "bearish"
    assert PATTERNS["bullish_engulfing"].candles == 2


@pytest.mark.parametrize(
    ("name", "series", "index"),
    [
        ("bullish_engulfing", [BEARISH_PREV, BULLISH_CUR], 1),
        ("bearish_engulfing", [BULLISH_PREV, BEARISH_CUR], 1),
        ("hammer", [HAMMER], 0),
        ("shooting_star", [SHOOTING_STAR], 0),
        ("bullish_pin_bar", [BULLISH_PIN], 0),
        ("bearish_pin_bar", [BEARISH_PIN], 0),
        ("doji", [DOJI], 0),
    ],
)
def test_detects_each_pattern(name: str, series: list[Candle], index: int) -> None:
    assert detect_pattern(series, index, name) is True


def test_engulfing_requires_two_completed_candles() -> None:
    assert detect_pattern([BULLISH_CUR], 0, "bullish_engulfing") is False
    assert detect_pattern([BEARISH_CUR], 0, "bearish_engulfing") is False


def test_engulfing_negative_cases() -> None:
    small_cur = _c(1.0990, 1.1025, 1.0985, 1.1020, 900)
    assert detect_pattern([BEARISH_PREV, small_cur], 1, "bullish_engulfing") is False
    assert detect_pattern([BULLISH_PREV, BEARISH_CUR], 1, "bullish_engulfing") is False
    assert detect_pattern([BEARISH_PREV, BULLISH_CUR], 1, "bearish_engulfing") is False
    assert detect_pattern([BULLISH_PREV, BULLISH_PREV], 1, "bearish_engulfing") is False


def test_hammer_negative_cases() -> None:
    bearish_close = _c(1.1020, 1.1030, 1.0890, 1.0980)
    long_upper = _c(1.0980, 1.1150, 1.0890, 1.1020)
    assert detect_pattern([bearish_close], 0, "hammer") is False
    assert detect_pattern([long_upper], 0, "hammer") is False
    assert detect_pattern([HAMMER], 0, "shooting_star") is False


def test_shooting_star_negative_case() -> None:
    bullish_close = _c(1.0980, 1.1110, 1.0970, 1.1020)
    assert detect_pattern([bullish_close], 0, "shooting_star") is False
    with pytest.raises(ValueError):
        detect_pattern([SHOOTING_STAR], 0, "hamer")


def test_pin_bar_requirements() -> None:
    weak_wick = _c(1.1000, 1.1025, 1.0980, 1.1020)
    assert detect_pattern([weak_wick], 0, "bullish_pin_bar") is False
    assert detect_pattern([BULLISH_PIN], 0, "bearish_pin_bar") is False
    assert detect_pattern([BEARISH_PIN], 0, "bullish_pin_bar") is False


def test_doji_negative_cases() -> None:
    assert detect_pattern([_c(1.1, 1.1, 1.1, 1.1)], 0, "doji") is False
    assert detect_pattern([_c(1.1000, 1.1030, 1.0970, 1.1010)], 0, "doji") is False


def test_detect_pattern_unknown_and_out_of_range() -> None:
    with pytest.raises(ValueError):
        detect_pattern([HAMMER], 0, "no_such_pattern")
    assert detect_pattern([HAMMER], 5, "hammer") is False
    assert detect_pattern([HAMMER], -1, "hammer") is False
    assert detect_pattern([], 0, "hammer") is False


def test_pattern_stop_loss_uses_extreme_wick() -> None:
    assert pattern_stop_loss([BEARISH_PREV, BULLISH_CUR], 1, "bullish_engulfing", "bullish") == 1.0985
    assert pattern_stop_loss([BULLISH_PREV, BEARISH_CUR], 1, "bearish_engulfing", "bearish") == 1.1070
    assert pattern_stop_loss([HAMMER], 0, "hammer", "bullish") == 1.0890
    assert pattern_stop_loss([SHOOTING_STAR], 0, "shooting_star", "bearish") == 1.1110
    with pytest.raises(ValueError):
        pattern_stop_loss([BULLISH_CUR], 0, "bullish_engulfing", "bullish")


def test_validate_pattern_for_direction() -> None:
    validate_pattern_for_direction("hammer", "bullish")
    validate_pattern_for_direction("shooting_star", "bearish")
    with pytest.raises(ValueError, match="neutral"):
        validate_pattern_for_direction("doji", "bullish")
    with pytest.raises(ValueError, match="strategy direction"):
        validate_pattern_for_direction("hammer", "bearish")
    with pytest.raises(ValueError, match="Direction"):
        validate_pattern_for_direction("hammer", "sideways")
    with pytest.raises(ValueError, match="Unknown pattern"):
        validate_pattern_for_direction("nope", "bullish")
