"""Shared candle builders for crafted engine tests."""
from __future__ import annotations

from datetime import datetime, timezone

from app.domain.candles import Candle

BASE_TS = int(datetime(2026, 1, 5, tzinfo=timezone.utc).timestamp())
H = 3600
M15 = 900
T_LAYER1_CLOSE = BASE_TS + 8 * H  # close time of the second H4 candle


def m15_from_h4(
    ts: int, o: float, h: float, l: float, c: float, volume: float = 1.0
) -> list[Candle]:
    """Build 16 M15 candles that aggregate into one H4 candle with the given OHLC."""
    out: list[Candle] = []
    for i in range(16):
        t = ts + i * M15
        if i == 0:
            out.append(Candle(t, o, h, l, o, volume))
        elif i == 15:
            out.append(Candle(t, c, c, c, c, volume))
        else:
            out.append(Candle(t, o, o, o, o, volume))
    return out


def bullish_setup_candles() -> tuple[list[Candle], int]:
    """H4 bullish engulfing + M15 bullish engulfing inside the monitoring window.

    Returns (candles, T) where T is the close time of the second H4 candle.
    Expected signal: entry 1.1070, stop-loss 1.0985, signal_ts = T + 1800.
    """
    T = T_LAYER1_CLOSE
    candles: list[Candle] = []
    candles += m15_from_h4(BASE_TS, 1.1050, 1.1060, 1.0990, 1.1000)
    candles += m15_from_h4(BASE_TS + 4 * H, 1.0990, 1.1070, 1.0985, 1.1060)
    candles.append(Candle(T, 1.1050, 1.1055, 1.0990, 1.1000, 1.0))
    candles.append(Candle(T + M15, 1.0990, 1.1080, 1.0985, 1.1070, 1.0))
    return candles, T


def bearish_setup_candles() -> tuple[list[Candle], int]:
    """Mirror scenario: H4 bearish engulfing + M15 bearish engulfing.

    Expected signal: entry 1.0990, stop-loss 1.1070, signal_ts = T + 1800.
    """
    T = T_LAYER1_CLOSE
    candles: list[Candle] = []
    candles += m15_from_h4(BASE_TS, 1.1000, 1.1060, 1.0990, 1.1050)
    candles += m15_from_h4(BASE_TS + 4 * H, 1.1060, 1.1070, 1.0985, 1.0990)
    candles.append(Candle(T, 1.1000, 1.1060, 1.0990, 1.1050, 1.0))
    candles.append(Candle(T + M15, 1.1060, 1.1070, 1.0985, 1.0990, 1.0))
    return candles, T


def flat_m15(start_ts: int, count: int, price: float = 1.1030, volume: float = 1.0) -> list[Candle]:
    """A run of zero-range M15 candles (never matches any pattern)."""
    return [
        Candle(start_ts + i * M15, price, price, price, price, volume)
        for i in range(count)
    ]
