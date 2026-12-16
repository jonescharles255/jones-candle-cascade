"""SQLite connection and schema management."""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS datasets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    source TEXT NOT NULL,
    row_count INTEGER NOT NULL,
    start_ts INTEGER NOT NULL,
    end_ts INTEGER NOT NULL,
    gap_count INTEGER NOT NULL DEFAULT 0,
    gaps_json TEXT NOT NULL DEFAULT '[]',
    sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS candles (
    dataset_id INTEGER NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
    ts INTEGER NOT NULL,
    open REAL NOT NULL,
    high REAL NOT NULL,
    low REAL NOT NULL,
    close REAL NOT NULL,
    volume REAL,
    PRIMARY KEY (dataset_id, ts)
);

CREATE TABLE IF NOT EXISTS strategies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    direction TEXT NOT NULL,
    layer_count INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS strategy_layers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    strategy_id INTEGER NOT NULL REFERENCES strategies(id) ON DELETE CASCADE,
    layer_index INTEGER NOT NULL,
    timeframe TEXT NOT NULL,
    pattern TEXT NOT NULL,
    UNIQUE(strategy_id, layer_index)
);

CREATE TABLE IF NOT EXISTS simulations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_id INTEGER NOT NULL REFERENCES datasets(id),
    strategy_id INTEGER NOT NULL REFERENCES strategies(id),
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    starting_balance REAL NOT NULL,
    leverage REAL NOT NULL,
    sizing_pct REAL NOT NULL,
    spread_pips REAL NOT NULL,
    slippage_pips REAL NOT NULL,
    max_trades_per_setup INTEGER NOT NULL,
    config_json TEXT NOT NULL,
    metrics_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    simulation_id INTEGER NOT NULL REFERENCES simulations(id) ON DELETE CASCADE,
    setup_id TEXT NOT NULL,
    direction TEXT NOT NULL,
    entry_ts INTEGER NOT NULL,
    entry_price REAL NOT NULL,
    exit_ts INTEGER NOT NULL,
    exit_price REAL NOT NULL,
    stop_loss REAL NOT NULL,
    units REAL NOT NULL,
    notional REAL NOT NULL,
    pnl REAL NOT NULL,
    exit_reason TEXT NOT NULL,
    pattern TEXT NOT NULL,
    timeframe TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    simulation_id INTEGER NOT NULL REFERENCES simulations(id) ON DELETE CASCADE,
    ts INTEGER NOT NULL,
    type TEXT NOT NULL,
    setup_id TEXT,
    message TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_candles_dataset ON candles(dataset_id, ts);
CREATE INDEX IF NOT EXISTS idx_layers_strategy ON strategy_layers(strategy_id, layer_index);
CREATE INDEX IF NOT EXISTS idx_trades_simulation ON trades(simulation_id, entry_ts);
CREATE INDEX IF NOT EXISTS idx_events_simulation ON events(simulation_id, ts);
"""


def default_db_path() -> Path:
    return Path(__file__).resolve().parents[2] / "data" / "jcc.db"


def connect(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: str | Path) -> None:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()
