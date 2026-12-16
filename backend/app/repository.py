"""SQLite persistence helpers for datasets and strategies."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .config import TIMEFRAMES
from .db import connect
from .domain.candles import Candle
from .domain.datasets import candles_sha256, compute_gaps
from .domain.strategy import Layer, validate_strategy


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# Datasets
# ---------------------------------------------------------------------------

def _dataset_dict(row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "symbol": row["symbol"],
        "timeframe": row["timeframe"],
        "source": row["source"],
        "row_count": row["row_count"],
        "start_ts": row["start_ts"],
        "end_ts": row["end_ts"],
        "gap_count": row["gap_count"],
        "gaps": json.loads(row["gaps_json"] or "[]"),
        "sha256": row["sha256"],
        "created_at": row["created_at"],
    }


def create_dataset(
    db_path: str | Path,
    *,
    name: str,
    symbol: str,
    timeframe: str,
    source: str,
    candles: list[Candle],
) -> dict:
    name = (name or "").strip()
    symbol = (symbol or "").strip().upper()
    if not name:
        raise ValueError("Dataset name is required")
    if not symbol:
        raise ValueError("Symbol is required")
    if timeframe not in TIMEFRAMES:
        raise ValueError(f"Unknown timeframe: {timeframe}")
    if not candles:
        raise ValueError("Dataset contains no candles")
    gap_count, gaps = compute_gaps(candles, timeframe)
    sha = candles_sha256(candles)
    conn = connect(db_path)
    try:
        cur = conn.execute(
            """INSERT INTO datasets
               (name, symbol, timeframe, source, row_count, start_ts, end_ts,
                gap_count, gaps_json, sha256, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                name,
                symbol,
                timeframe,
                source,
                len(candles),
                candles[0].ts,
                candles[-1].ts,
                gap_count,
                json.dumps(gaps),
                sha,
                _now(),
            ),
        )
        dataset_id = cur.lastrowid
        conn.executemany(
            "INSERT INTO candles (dataset_id, ts, open, high, low, close, volume) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ((dataset_id, c.ts, c.open, c.high, c.low, c.close, c.volume) for c in candles),
        )
        conn.commit()
    finally:
        conn.close()
    row = get_dataset(db_path, int(dataset_id))
    assert row is not None
    return row


def list_datasets(db_path: str | Path) -> list[dict]:
    conn = connect(db_path)
    try:
        rows = conn.execute("SELECT * FROM datasets ORDER BY id DESC").fetchall()
        return [_dataset_dict(r) for r in rows]
    finally:
        conn.close()


def get_dataset(db_path: str | Path, dataset_id: int) -> dict | None:
    conn = connect(db_path)
    try:
        row = conn.execute("SELECT * FROM datasets WHERE id = ?", (dataset_id,)).fetchone()
        return _dataset_dict(row) if row else None
    finally:
        conn.close()


def get_dataset_candles(db_path: str | Path, dataset_id: int) -> list[Candle] | None:
    conn = connect(db_path)
    try:
        exists = conn.execute("SELECT 1 FROM datasets WHERE id = ?", (dataset_id,)).fetchone()
        if not exists:
            return None
        rows = conn.execute(
            "SELECT ts, open, high, low, close, volume FROM candles WHERE dataset_id = ? ORDER BY ts ASC",
            (dataset_id,),
        ).fetchall()
        return [
            Candle(ts=r["ts"], open=r["open"], high=r["high"], low=r["low"], close=r["close"], volume=r["volume"])
            for r in rows
        ]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

def _strategy_layers(conn, strategy_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT layer_index, timeframe, pattern FROM strategy_layers WHERE strategy_id = ? ORDER BY layer_index",
        (strategy_id,),
    ).fetchall()
    return [{"layer_index": r["layer_index"], "timeframe": r["timeframe"], "pattern": r["pattern"]} for r in rows]


def _strategy_dict(row, layers: list[dict]) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"],
        "direction": row["direction"],
        "layer_count": row["layer_count"],
        "layers": layers,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _as_layers(layers: list[dict]) -> list[Layer]:
    return [Layer(timeframe=str(l["timeframe"]), pattern=str(l["pattern"])) for l in layers]


def create_strategy(
    db_path: str | Path,
    *,
    name: str,
    description: str,
    direction: str,
    layers: list[dict],
) -> dict:
    name = (name or "").strip()
    if not name:
        raise ValueError("Strategy name is required")
    parsed = _as_layers(layers)
    validate_strategy(direction, parsed)
    now = _now()
    conn = connect(db_path)
    try:
        cur = conn.execute(
            "INSERT INTO strategies (name, description, direction, layer_count, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (name, (description or "").strip(), direction, len(parsed), now, now),
        )
        strategy_id = int(cur.lastrowid)
        conn.executemany(
            "INSERT INTO strategy_layers (strategy_id, layer_index, timeframe, pattern) VALUES (?, ?, ?, ?)",
            ((strategy_id, i, layer.timeframe, layer.pattern) for i, layer in enumerate(parsed)),
        )
        conn.commit()
    finally:
        conn.close()
    strategy = get_strategy(db_path, strategy_id)
    assert strategy is not None
    return strategy


def update_strategy(
    db_path: str | Path,
    strategy_id: int,
    *,
    name: str,
    description: str,
    direction: str,
    layers: list[dict],
) -> dict:
    name = (name or "").strip()
    if not name:
        raise ValueError("Strategy name is required")
    parsed = _as_layers(layers)
    validate_strategy(direction, parsed)
    conn = connect(db_path)
    try:
        exists = conn.execute("SELECT 1 FROM strategies WHERE id = ?", (strategy_id,)).fetchone()
        if not exists:
            raise LookupError("Strategy not found")
        conn.execute(
            "UPDATE strategies SET name = ?, description = ?, direction = ?, layer_count = ?, updated_at = ? WHERE id = ?",
            (name, (description or "").strip(), direction, len(parsed), _now(), strategy_id),
        )
        conn.execute("DELETE FROM strategy_layers WHERE strategy_id = ?", (strategy_id,))
        conn.executemany(
            "INSERT INTO strategy_layers (strategy_id, layer_index, timeframe, pattern) VALUES (?, ?, ?, ?)",
            ((strategy_id, i, layer.timeframe, layer.pattern) for i, layer in enumerate(parsed)),
        )
        conn.commit()
    finally:
        conn.close()
    strategy = get_strategy(db_path, strategy_id)
    assert strategy is not None
    return strategy


def get_strategy(db_path: str | Path, strategy_id: int) -> dict | None:
    conn = connect(db_path)
    try:
        row = conn.execute("SELECT * FROM strategies WHERE id = ?", (strategy_id,)).fetchone()
        if not row:
            return None
        return _strategy_dict(row, _strategy_layers(conn, strategy_id))
    finally:
        conn.close()


def list_strategies(db_path: str | Path) -> list[dict]:
    conn = connect(db_path)
    try:
        rows = conn.execute("SELECT * FROM strategies ORDER BY id DESC").fetchall()
        return [_strategy_dict(r, _strategy_layers(conn, r["id"])) for r in rows]
    finally:
        conn.close()


def delete_strategy(db_path: str | Path, strategy_id: int) -> None:
    conn = connect(db_path)
    try:
        exists = conn.execute("SELECT 1 FROM strategies WHERE id = ?", (strategy_id,)).fetchone()
        if not exists:
            raise LookupError("Strategy not found")
        used = conn.execute("SELECT COUNT(*) AS n FROM simulations WHERE strategy_id = ?", (strategy_id,)).fetchone()["n"]
        if used:
            raise ValueError("Cannot delete a strategy that has saved simulations")
        conn.execute("DELETE FROM strategies WHERE id = ?", (strategy_id,))
        conn.commit()
    finally:
        conn.close()
