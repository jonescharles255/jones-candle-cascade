"""Aggregation tests: OHLCV construction, alignment and no partial candles."""
from __future__ import annotations

import pytest

from app.domain.aggregation import aggregate_candles, aggregate_for_timeframes
from app.domain.candles import Candle

M15 = 900
H = 3600
D = 86400
BASE = 1_767_571_200  # 2026-01-05T00:00:00Z, aligned to every timeframe


def _series(n: int, start: int = BASE) -> list[Candle]:
    out: list[Candle] = []
    for i in range(n):
        o = 1.10 + i * 0.0001
        out.append(
            Candle(
                ts=start + i * M15,
                open=round(o, 5),
                high=round(o + 0.0005 + (i % 3) * 0.0001, 5),
                low=round(o - 0.0005, 5),
                close=round(o + 0.0001, 5),
                volume=10.0 + i,
            )
        )
    return out


def test_m15_to_h1_ohlcv() -> None:
    base = _series(8)
    h1 = aggregate_candles(base, "M15", "H1")
    assert len(h1) == 2
    first = h1[0]
    chunk = base[:4]
    assert first.ts == BASE
    assert first.open == chunk[0].open
    assert first.close == chunk[-1].close
    assert first.high == max(c.high for c in chunk)
    assert first.low == min(c.low for c in chunk)
    assert first.volume == pytest.approx(sum(c.volume for c in chunk))
    assert h1[1].ts == BASE + H


def test_partial_higher_timeframe_candle_is_never_emitted() -> None:
    assert aggregate_candles(_series(15), "M15", "H4") == []
    assert len(aggregate_candles(_series(16), "M15", "H4")) == 1
    four_hours = aggregate_candles(_series(32), "M15", "H4")
    assert len(four_hours) == 2
    assert [c.ts for c in four_hours] == [BASE, BASE + 4 * H]


def test_h4_to_d1_aggregation_and_utc_midnight_alignment() -> None:
    m15 = _series(96)  # one full UTC day
    h4 = aggregate_candles(m15, "M15", "H4")
    assert len(h4) == 6
    assert [c.ts for c in h4] == [BASE + i * 4 * H for i in range(6)]
    d1 = aggregate_candles(m15, "M15", "D1")
    assert len(d1) == 1
    assert d1[0].ts == BASE
    assert d1[0].open == m15[0].open
    assert d1[0].close == m15[-1].close
    assert d1[0].high == max(c.high for c in m15)
    assert d1[0].low == min(c.low for c in m15)
    assert d1[0].volume == pytest.approx(sum(c.volume for c in m15))
    assert aggregate_candles(m15[:95], "M15", "D1") == []


def test_same_timeframe_returns_a_copy() -> None:
    base = _series(4)
    same = aggregate_candles(base, "M15", "M15")
    assert same == base
    assert same is not base


def test_timeframe_validation() -> None:
    base = _series(4)
    with pytest.raises(ValueError, match="lower timeframe"):
        aggregate_candles(base, "H4", "M15")
    with pytest.raises(ValueError, match="Unknown base timeframe"):
        aggregate_candles(base, "H2", "H4")
    with pytest.raises(ValueError, match="Unknown target timeframe"):
        aggregate_candles(base, "M15", "H2")


def test_rejects_misaligned_and_unsorted_input() -> None:
    misaligned = [Candle(BASE + 60, 1.1, 1.11, 1.09, 1.105)]
    with pytest.raises(ValueError, match="not aligned"):
        aggregate_candles(misaligned, "M15", "H1")

    base = _series(20)
    base[4], base[16] = base[16], base[4]
    with pytest.raises(ValueError, match="sorted ascending"):
        aggregate_candles(base, "M15", "H4")


def test_aggregate_for_timeframes() -> None:
    base = _series(16)
    result = aggregate_for_timeframes(base, "M15", {"M15", "H1", "H4"})
    assert set(result) == {"M15", "H1", "H4"}
    assert result["M15"] == base and result["M15"] is not base
    assert len(result["H1"]) == 4
    assert len(result["H4"]) == 1
