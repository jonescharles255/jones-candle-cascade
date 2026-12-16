"""SQLite persistence for simulation runs, trades and strategy events."""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from .db import connect
from .domain.execution import BacktestResult, SimulationConfig


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _simulation_row(row) -> dict:
    return {
        "id": row["id"],
        "dataset_id": row["dataset_id"],
        "dataset_name": row["dataset_name"],
        "strategy_id": row["strategy_id"],
        "strategy_name": row["strategy_name"],
        "mode": row["mode"],
        "status": row["status"],
        "config": json.loads(row["config_json"] or "{}"),
        "metrics": json.loads(row["metrics_json"] or "{}"),
        "created_at": row["created_at"],
    }


def create_simulation(
    db_path: str | Path,
    *,
    dataset_id: int,
    strategy_id: int,
    config: SimulationConfig,
) -> int:
    """Insert a simulation in the 'running' state and return its id."""
    config.validate()
    conn = connect(db_path)
    try:
        if not conn.execute("SELECT 1 FROM datasets WHERE id = ?", (dataset_id,)).fetchone():
            raise LookupError("Dataset not found")
        if not conn.execute("SELECT 1 FROM strategies WHERE id = ?", (strategy_id,)).fetchone():
            raise LookupError("Strategy not found")
        cur = conn.execute(
            """INSERT INTO simulations
               (dataset_id, strategy_id, mode, status, starting_balance, leverage,
                sizing_pct, spread_pips, slippage_pips, max_trades_per_setup,
                config_json, metrics_json, created_at)
               VALUES (?, ?, ?, 'running', ?, ?, ?, ?, ?, ?, ?, '{}', ?)""",
            (
                dataset_id,
                strategy_id,
                config.mode,
                config.starting_balance,
                config.leverage,
                config.sizing_pct,
                config.spread_pips,
                config.slippage_pips,
                config.max_trades_per_setup,
                json.dumps(asdict(config)),
                _now(),
            ),
        )
        simulation_id = int(cur.lastrowid)
        conn.commit()
        return simulation_id
    finally:
        conn.close()


def complete_simulation(
    db_path: str | Path,
    simulation_id: int,
    result: BacktestResult,
) -> None:
    """Write trades, events and metrics, then mark completed in one transaction."""
    conn = connect(db_path)
    try:
        with conn:
            exists = conn.execute(
                "SELECT 1 FROM simulations WHERE id = ?", (simulation_id,)
            ).fetchone()
            if not exists:
                raise LookupError("Simulation not found")
            conn.execute("DELETE FROM trades WHERE simulation_id = ?", (simulation_id,))
            conn.execute("DELETE FROM events WHERE simulation_id = ?", (simulation_id,))
            conn.executemany(
                """INSERT INTO trades
                   (simulation_id, setup_id, direction, entry_ts, entry_price,
                    exit_ts, exit_price, stop_loss, units, notional, pnl,
                    exit_reason, pattern, timeframe)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        simulation_id,
                        trade.setup_id,
                        trade.direction,
                        trade.entry_ts,
                        trade.entry_price,
                        trade.exit_ts,
                        trade.exit_price,
                        trade.stop_loss,
                        trade.units,
                        trade.notional,
                        trade.pnl,
                        trade.exit_reason,
                        trade.pattern,
                        trade.timeframe,
                    )
                    for trade in result.trades
                ],
            )
            conn.executemany(
                """INSERT INTO events
                   (simulation_id, ts, type, setup_id, message)
                   VALUES (?, ?, ?, ?, ?)""",
                [
                    (simulation_id, event.ts, event.type, event.setup_id, event.message)
                    for event in result.events
                ],
            )
            conn.execute(
                """UPDATE simulations
                   SET status = 'completed', config_json = ?, metrics_json = ?
                   WHERE id = ?""",
                (
                    json.dumps(asdict(result.config)),
                    json.dumps(result.metrics),
                    simulation_id,
                ),
            )
    finally:
        conn.close()


def get_simulation(db_path: str | Path, simulation_id: int) -> dict | None:
    conn = connect(db_path)
    try:
        row = conn.execute(
            """SELECT s.*, d.name AS dataset_name, st.name AS strategy_name
               FROM simulations s
               JOIN datasets d ON d.id = s.dataset_id
               JOIN strategies st ON st.id = s.strategy_id
               WHERE s.id = ?""",
            (simulation_id,),
        ).fetchone()
        if not row:
            return None
        trades = conn.execute(
            "SELECT * FROM trades WHERE simulation_id = ? ORDER BY entry_ts ASC, id ASC",
            (simulation_id,),
        ).fetchall()
        events = conn.execute(
            "SELECT * FROM events WHERE simulation_id = ? ORDER BY ts ASC, id ASC",
            (simulation_id,),
        ).fetchall()
        data = _simulation_row(row)
        data["trades"] = [
            {key: trade[key] for key in trade.keys() if key not in ("id", "simulation_id")}
            for trade in trades
        ]
        data["events"] = [
            {key: event[key] for key in event.keys() if key not in ("id", "simulation_id")}
            for event in events
        ]
        return data
    finally:
        conn.close()


def list_simulations(db_path: str | Path) -> list[dict]:
    conn = connect(db_path)
    try:
        rows = conn.execute(
            """SELECT s.id, s.dataset_id, s.strategy_id, s.mode, s.status,
                      s.starting_balance, s.leverage, s.sizing_pct,
                      s.config_json, s.metrics_json, s.created_at,
                      d.name AS dataset_name, st.name AS strategy_name
               FROM simulations s
               JOIN datasets d ON d.id = s.dataset_id
               JOIN strategies st ON st.id = s.strategy_id
               ORDER BY s.id DESC"""
        ).fetchall()
        return [
            {
                "id": row["id"],
                "dataset_id": row["dataset_id"],
                "dataset_name": row["dataset_name"],
                "strategy_id": row["strategy_id"],
                "strategy_name": row["strategy_name"],
                "mode": row["mode"],
                "status": row["status"],
                "starting_balance": row["starting_balance"],
                "leverage": row["leverage"],
                "sizing_pct": row["sizing_pct"],
                "metrics": json.loads(row["metrics_json"] or "{}"),
                "created_at": row["created_at"],
            }
            for row in rows
        ]
    finally:
        conn.close()


def delete_simulation(db_path: str | Path, simulation_id: int) -> None:
    conn = connect(db_path)
    try:
        exists = conn.execute(
            "SELECT 1 FROM simulations WHERE id = ?", (simulation_id,)
        ).fetchone()
        if not exists:
            raise LookupError("Simulation not found")
        conn.execute("DELETE FROM simulations WHERE id = ?", (simulation_id,))
        conn.commit()
    finally:
        conn.close()
