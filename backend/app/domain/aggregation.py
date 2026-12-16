"""Deterministic higher-timeframe aggregation from a base timeframe."""
from __future__ import annotations

from ..config import TIMEFRAMES
from .candles import Candle


def aggregate_candles(
    base_candles: list[Candle],
    base_tf: str,
    target_tf: str,
) -> list[Candle]:
    """Aggregate completed base candles into ``target_tf`` buckets.

    Buckets are aligned to the UTC epoch (e.g. H4 boundaries at 00:00, 04:00,
    08:00 ...; D1 at 00:00 UTC). The final bucket is emitted only when its close
    time is at or before the last base candle's close time, so a partially formed
    higher-timeframe candle is never exposed.
    """
    if base_tf not in TIMEFRAMES:
        raise ValueError(f"Unknown base timeframe: {base_tf}")
    if target_tf not in TIMEFRAMES:
        raise ValueError(f"Unknown target timeframe: {target_tf}")
    base_sec = TIMEFRAMES[base_tf]
    target_sec = TIMEFRAMES[target_tf]
    if target_sec < base_sec:
        raise ValueError(f"Cannot aggregate {base_tf} up to lower timeframe {target_tf}")
    if target_sec == base_sec:
        return list(base_candles)

    buckets: list[Candle] = []
    for c in base_candles:
        if c.ts % base_sec != 0:
            raise ValueError(f"Candle timestamp {c.ts} is not aligned to {base_tf}")
        bucket = c.ts - (c.ts % target_sec)
        if not buckets:
            buckets.append(Candle(ts=bucket, open=c.open, high=c.high, low=c.low, close=c.close, volume=c.volume))
            continue
        last = buckets[-1]
        if bucket < last.ts:
            raise ValueError("Base candles must be sorted ascending by timestamp")
        if bucket == last.ts:
            volume = None if last.volume is None or c.volume is None else last.volume + c.volume
            buckets[-1] = Candle(
                ts=last.ts,
                open=last.open,
                high=max(last.high, c.high),
                low=min(last.low, c.low),
                close=c.close,
                volume=volume,
            )
        else:
            buckets.append(Candle(ts=bucket, open=c.open, high=c.high, low=c.low, close=c.close, volume=c.volume))

    if base_candles:
        last_base_close = base_candles[-1].ts + base_sec
        if buckets and buckets[-1].ts + target_sec > last_base_close:
            buckets.pop()
    return buckets


def aggregate_for_timeframes(
    base_candles: list[Candle],
    base_tf: str,
    timeframes: set[str] | list[str],
) -> dict[str, list[Candle]]:
    result: dict[str, list[Candle]] = {}
    for tf in timeframes:
        result[tf] = list(base_candles) if tf == base_tf else aggregate_candles(base_candles, base_tf, tf)
    return result
