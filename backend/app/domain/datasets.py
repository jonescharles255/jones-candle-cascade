"""Dataset generation, CSV validation and hashing."""
from __future__ import annotations

import csv
import hashlib
import io
import math
import random
import re
from datetime import datetime, timedelta, timezone

from ..config import TIMEFRAMES
from .candles import Candle


class DatasetValidationError(ValueError):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors[:5]))


def parse_timestamp(value: str) -> int:
    s = str(value).strip()
    if not s:
        raise ValueError("empty timestamp")
    if re.fullmatch(r"-?\d+(\.\d+)?", s):
        return int(float(s))
    candidate = s.replace("Z", "+00:00")
    for fmt in (None, "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S"):
        try:
            if fmt is None:
                dt = datetime.fromisoformat(candidate)
            else:
                dt = datetime.strptime(s, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return int(dt.timestamp())
        except ValueError:
            continue
    raise ValueError(f"unrecognized timestamp '{s}'")


def parse_csv(csv_text: str, timeframe: str = "M15") -> tuple[list[Candle], dict]:
    """Validate OHLC CSV text. Raises DatasetValidationError with all row errors."""
    if timeframe not in TIMEFRAMES:
        raise DatasetValidationError([f"Unknown timeframe: {timeframe}"])
    if not csv_text or not csv_text.strip():
        raise DatasetValidationError(["CSV content is empty"])

    reader = csv.DictReader(io.StringIO(csv_text))
    if not reader.fieldnames:
        raise DatasetValidationError(["CSV has no header row"])
    headers = {h.strip().lower(): h for h in reader.fieldnames if h is not None}
    required = ["timestamp", "open", "high", "low", "close"]
    missing = [h for h in required if h not in headers]
    if missing:
        raise DatasetValidationError([f"Missing required column(s): {', '.join(missing)}"])

    errors: list[str] = []
    candles: list[Candle] = []
    seen_ts: set[int] = set()
    previous_ts: int | None = None
    row_count = 0

    for row_number, raw_row in enumerate(reader, start=2):
        if raw_row is None:
            continue
        if all((v is None or str(v).strip() == "") for v in raw_row.values()):
            continue
        row_count += 1
        row = {
            key.strip().lower(): (raw_row.get(original) if raw_row.get(original) is not None else "").strip()
            for key, original in headers.items()
        }
        try:
            ts = parse_timestamp(row["timestamp"])
            open_ = float(row["open"])
            high = float(row["high"])
            low = float(row["low"])
            close = float(row["close"])
            volume_raw = row.get("volume", "")
            volume = float(volume_raw) if volume_raw not in ("", None) else None
        except (ValueError, KeyError) as exc:
            errors.append(f"Row {row_number}: {exc}")
            continue

        values = [open_, high, low, close] + ([volume] if volume is not None else [])
        if any(not math.isfinite(v) for v in values):
            errors.append(f"Row {row_number}: non-finite numeric value")
            continue
        if ts in seen_ts:
            errors.append(f"Row {row_number}: duplicate timestamp {ts}")
            continue
        if previous_ts is not None and ts < previous_ts:
            errors.append(f"Row {row_number}: timestamp {ts} is earlier than previous row {previous_ts}")
            continue
        candle = Candle(ts=ts, open=open_, high=high, low=low, close=close, volume=volume)
        try:
            candle.validate()
        except ValueError as exc:
            errors.append(f"Row {row_number}: invalid OHLC ({exc})")
            continue
        seen_ts.add(ts)
        previous_ts = ts
        candles.append(candle)
        if len(errors) >= 100:
            errors.append("Too many errors; stopping validation after 100 issues")
            break

    if not candles and not errors:
        errors.append("CSV contains no data rows")
    if errors:
        raise DatasetValidationError(errors)

    gap_count, gaps = compute_gaps(candles, timeframe)
    report = {
        "row_count": len(candles),
        "start_ts": candles[0].ts,
        "end_ts": candles[-1].ts,
        "gap_count": gap_count,
        "gaps": gaps,
    }
    return candles, report


def compute_gaps(candles: list[Candle], timeframe: str) -> tuple[int, list[dict]]:
    """Identify missing intervals between consecutive candles."""
    expected = TIMEFRAMES[timeframe]
    gaps: list[dict] = []
    gap_count = 0
    for prev, cur in zip(candles, candles[1:]):
        diff = cur.ts - prev.ts
        if diff > expected:
            gap_count += 1
            if len(gaps) < 100:
                gaps.append({
                    "from_ts": prev.ts,
                    "to_ts": cur.ts,
                    "missing_intervals": int(diff // expected) - 1,
                    "seconds": diff,
                })
    return gap_count, gaps


def candles_sha256(candles: list[Candle]) -> str:
    h = hashlib.sha256()
    for c in candles:
        vol = "" if c.volume is None else f"{c.volume:.8f}"
        h.update(f"{c.ts},{c.open:.8f},{c.high:.8f},{c.low:.8f},{c.close:.8f},{vol}\n".encode())
    return h.hexdigest()


def generate_synthetic_eurusd(
    seed: int = 42,
    days: int = 14,
    start: str = "2026-01-05T00:00:00Z",
    start_price: float = 1.10,
) -> list[Candle]:
    """Generate deterministic synthetic EUR/USD M15 candles (business days, 24h)."""
    if days < 1 or days > 365:
        raise ValueError("days must be between 1 and 365")
    rng = random.Random(seed)
    cursor = datetime.fromtimestamp(parse_timestamp(start), tz=timezone.utc)
    price = float(start_price)
    candles: list[Candle] = []
    produced_days = 0
    while produced_days < days:
        if cursor.weekday() >= 5:  # Saturday/Sunday
            cursor = (cursor + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            continue
        day_start = cursor.replace(hour=0, minute=0, second=0, microsecond=0)
        for bar in range(96):  # 96 x 15 minutes = 24 hours
            ts = int(day_start.timestamp()) + bar * TIMEFRAMES["M15"]
            hour = (bar * 15) // 60
            if 7 <= hour < 17:
                session = 1.6
            elif 12 <= hour < 21:
                session = 1.0
            else:
                session = 0.45
            open_ = price
            delta = rng.gauss(0.0, 0.00055 * session)
            price = max(0.5, price * (1.0 + delta))
            close = round(price, 5)
            noise = abs(rng.gauss(0.0, 0.00035 * session))
            high = round(max(open_, close) + noise * (0.6 + rng.random()), 5)
            low = round(max(0.00001, min(open_, close) - noise * (0.6 + rng.random())), 5)
            open_ = round(open_, 5)
            high = max(high, open_, close)
            low = min(low, open_, close)
            volume = round(400 + rng.random() * 1200 + session * 300, 2)
            candles.append(Candle(ts=ts, open=open_, high=high, low=low, close=close, volume=volume))
        produced_days += 1
        cursor = (day_start + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return candles
