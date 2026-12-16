"""Dataset tests: CSV validation, gaps, hashing and deterministic synthetic data."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.domain.candles import Candle
from app.domain.datasets import (
    DatasetValidationError,
    candles_sha256,
    compute_gaps,
    generate_synthetic_eurusd,
    parse_csv,
    parse_timestamp,
)

HEADER = "timestamp,open,high,low,close,volume"
GOOD_CSV = (
    HEADER
    + "\n2026-01-05T00:00:00Z,1.10,1.11,1.09,1.105,100"
    + "\n2026-01-05T00:15:00Z,1.105,1.12,1.10,1.115,120\n"
)


def _errors(csv_text: str, timeframe: str = "M15") -> list[str]:
    with pytest.raises(DatasetValidationError) as exc:
        parse_csv(csv_text, timeframe)
    return exc.value.errors


def test_parse_csv_valid_rows_and_report() -> None:
    candles, report = parse_csv(GOOD_CSV, "M15")
    assert len(candles) == 2
    assert candles[0].ts == 1_767_571_200
    assert candles[1].ts == 1_767_571_200 + 900
    assert candles[0].open == 1.10
    assert candles[1].close == 1.115
    assert candles[0].volume == 100.0
    assert report["row_count"] == 2
    assert report["start_ts"] == candles[0].ts
    assert report["end_ts"] == candles[1].ts
    assert report["gap_count"] == 0
    assert report["gaps"] == []


def test_parse_csv_accepts_epoch_seconds_case_insensitive_headers_and_no_volume() -> None:
    text = " Timestamp ,OPEN,High,Low,Close\n1767571200,1.10,1.11,1.09,1.105\n"
    candles, report = parse_csv(text, "M15")
    assert report["row_count"] == 1
    assert candles[0].ts == 1_767_571_200
    assert candles[0].volume is None


def test_parse_csv_reports_gaps() -> None:
    text = HEADER + (
        "\n2026-01-05T00:00:00Z,1.10,1.11,1.09,1.105,100"
        "\n2026-01-05T00:45:00Z,1.105,1.12,1.10,1.115,120\n"
    )
    candles, report = parse_csv(text, "M15")
    assert len(candles) == 2
    assert report["gap_count"] == 1
    gap = report["gaps"][0]
    assert gap["missing_intervals"] == 2
    assert gap["seconds"] == 2700
    assert gap["from_ts"] == candles[0].ts
    assert gap["to_ts"] == candles[1].ts


def test_compute_gaps_direct() -> None:
    candles = [
        Candle(0, 1.1, 1.11, 1.09, 1.105),
        Candle(1800, 1.1, 1.11, 1.09, 1.105),
        Candle(2700, 1.1, 1.11, 1.09, 1.105),
    ]
    count, gaps = compute_gaps(candles, "M15")
    assert count == 1
    assert len(gaps) == 1
    assert gaps[0]["missing_intervals"] == 1
    assert gaps[0]["seconds"] == 1800


@pytest.mark.parametrize(
    ("csv_text", "fragment"),
    [
        ("", "empty"),
        ("   \n  ", "empty"),
        (HEADER + "\n", "no data rows"),
        ("timestamp,open,high,low\n2026-01-05T00:00:00Z,1.1,1.2,1.0\n", "Missing required column"),
        (HEADER + "\n2026-01-05T00:00:00Z,1.10,1.00,1.20,1.10,1\n", "invalid OHLC"),
        (
            HEADER
            + "\n2026-01-05T00:00:00Z,1.10,1.11,1.09,1.105,1"
            + "\n2026-01-05T00:00:00Z,1.10,1.11,1.09,1.105,1\n",
            "duplicate timestamp",
        ),
        (
            HEADER
            + "\n2026-01-05T00:15:00Z,1.10,1.11,1.09,1.105,1"
            + "\n2026-01-05T00:00:00Z,1.10,1.11,1.09,1.105,1\n",
            "earlier than previous row",
        ),
        (HEADER + "\n2026-01-05T00:00:00Z,1.10,nan,1.09,1.105,1\n", "non-finite"),
        (HEADER + "\n2026-01-05T00:00:00Z,abc,1.11,1.09,1.105,1\n", "Row 2"),
        (HEADER + "\nnot-a-date,1.10,1.11,1.09,1.105,1\n", "Row 2"),
        (
            HEADER
            + "\n2026-01-05T00:00:00Z,1.10,1.11,1.09,1.105,-5\n",
            "volume must be non-negative",
        ),
    ],
)
def test_parse_csv_rejects_bad_input(csv_text: str, fragment: str | None) -> None:
    errors = _errors(csv_text)
    assert errors
    if fragment is not None:
        assert any(fragment in e for e in errors), errors


def test_parse_csv_rejects_unknown_timeframe() -> None:
    errors = _errors(GOOD_CSV, "H2")
    assert any("Unknown timeframe" in e for e in errors)


def test_parse_csv_accumulates_multiple_row_errors() -> None:
    text = HEADER + (
        "\n2026-01-05T00:00:00Z,1.10,1.00,1.20,1.10,1"
        "\n2026-01-05T00:15:00Z,1.10,1.11,1.09,1.105,1"
        "\n2026-01-05T00:15:00Z,1.10,1.11,1.09,1.105,1\n"
    )
    errors = _errors(text)
    assert len(errors) == 2
    assert any("invalid OHLC" in e for e in errors)
    assert any("duplicate timestamp" in e for e in errors)


def test_parse_timestamp_variants() -> None:
    expected = 1_767_571_200
    assert parse_timestamp("2026-01-05T00:00:00Z") == expected
    assert parse_timestamp("2026-01-05T00:00:00+00:00") == expected
    assert parse_timestamp("2026-01-05 00:00:00") == expected
    assert parse_timestamp("2026-01-05T00:00") == expected
    assert parse_timestamp("1767571200") == expected
    with pytest.raises(ValueError):
        parse_timestamp("")
    with pytest.raises(ValueError):
        parse_timestamp("not-a-date")


def test_candles_sha256_is_stable_and_sensitive() -> None:
    candles, _ = parse_csv(GOOD_CSV, "M15")
    assert candles_sha256(candles) == candles_sha256(candles)
    assert len(candles_sha256(candles)) == 64
    altered = list(candles)
    altered[1] = Candle(candles[1].ts, candles[1].open, candles[1].high, candles[1].low, 1.116, candles[1].volume)
    assert candles_sha256(altered) != candles_sha256(candles)


def test_synthetic_generator_is_deterministic_and_valid() -> None:
    first = generate_synthetic_eurusd(seed=7, days=3)
    second = generate_synthetic_eurusd(seed=7, days=3)
    other = generate_synthetic_eurusd(seed=8, days=3)
    assert first == second
    assert candles_sha256(first) == candles_sha256(second)
    assert first != other
    assert len(first) == 3 * 96
    for i, c in enumerate(first):
        c.validate()
        assert c.ts % 900 == 0
        if i:
            assert c.ts > first[i - 1].ts
        day = datetime.fromtimestamp(c.ts, tz=timezone.utc).weekday()
        assert day < 5
        assert c.high >= max(c.open, c.close)
        assert c.low <= min(c.open, c.close)
        assert c.volume is not None and c.volume >= 0


def test_synthetic_generator_skips_weekends() -> None:
    # 2026-01-09 is a Friday; the next business day is Monday 2026-01-12.
    candles = generate_synthetic_eurusd(seed=1, days=2, start="2026-01-09T00:00:00Z")
    assert len(candles) == 2 * 96
    days = {datetime.fromtimestamp(c.ts, tz=timezone.utc).date().isoformat() for c in candles}
    assert days == {"2026-01-09", "2026-01-12"}


def test_synthetic_generator_rejects_bad_day_counts() -> None:
    with pytest.raises(ValueError):
        generate_synthetic_eurusd(days=0)
    with pytest.raises(ValueError):
        generate_synthetic_eurusd(days=366)
