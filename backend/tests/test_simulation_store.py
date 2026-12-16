"""Persistence tests for simulation runs, trades and events."""
from __future__ import annotations

import pytest

from app import repository, simulation_store as store
from app.db import connect
from app.domain.datasets import generate_synthetic_eurusd
from app.domain.execution import SimulationConfig, run_backtest
from app.domain.strategy import Layer, StrategyDefinition

LAYERS = [
    {"timeframe": "H4", "pattern": "bullish_engulfing"},
    {"timeframe": "M15", "pattern": "bullish_engulfing"},
]


def _seed(db_path):
    candles = generate_synthetic_eurusd(seed=42, days=5)
    dataset = repository.create_dataset(
        db_path, name="Synth", symbol="EURUSD", timeframe="M15", source="synthetic", candles=candles
    )
    strategy = repository.create_strategy(
        db_path, name="Strat", description="", direction="bullish", layers=LAYERS
    )
    return candles, dataset, strategy


def _result(candles, config: SimulationConfig, strategy_id: int):
    strategy = StrategyDefinition(
        "bullish",
        (Layer("H4", "bullish_engulfing"), Layer("M15", "bullish_engulfing")),
    )
    return run_backtest(candles, "M15", strategy, config, strategy_id=strategy_id, simulation_id="sim")


def test_simulation_lifecycle(db_path) -> None:
    candles, dataset, strategy = _seed(db_path)
    config = SimulationConfig()
    sim_id = store.create_simulation(db_path, dataset_id=dataset["id"], strategy_id=strategy["id"], config=config)
    assert isinstance(sim_id, int)

    running = store.get_simulation(db_path, sim_id)
    assert running["status"] == "running"
    assert running["trades"] == []
    assert running["events"] == []
    assert running["metrics"] == {}
    assert running["config"]["starting_balance"] == 10_000.0
    assert running["config"]["leverage"] == 100.0
    assert running["dataset_name"] == "Synth"
    assert running["strategy_name"] == "Strat"

    listed = store.list_simulations(db_path)
    assert len(listed) == 1
    assert listed[0]["id"] == sim_id
    assert listed[0]["status"] == "running"
    assert listed[0]["metrics"] == {}
    assert listed[0]["dataset_name"] == "Synth"
    assert listed[0]["strategy_name"] == "Strat"
    assert listed[0]["starting_balance"] == 10_000.0

    result = _result(candles, config, strategy["id"])
    store.complete_simulation(db_path, sim_id, result)

    done = store.get_simulation(db_path, sim_id)
    assert done["status"] == "completed"
    assert len(done["trades"]) == len(result.trades) == 2
    assert len(done["events"]) == len(result.events) == 8
    assert done["metrics"]["total_trades"] == 2
    assert done["metrics"]["final_balance"] == pytest.approx(result.final_balance, abs=1e-6)
    assert done["config"]["leverage"] == 100.0
    for trade in done["trades"]:
        assert "id" not in trade and "simulation_id" not in trade
        assert set(trade) == {
            "setup_id", "direction", "entry_ts", "entry_price", "exit_ts", "exit_price",
            "stop_loss", "units", "notional", "pnl", "exit_reason", "pattern", "timeframe",
        }
    entries = [t["entry_ts"] for t in done["trades"]]
    assert entries == sorted(entries)
    event_times = [e["ts"] for e in done["events"]]
    assert event_times == sorted(event_times)

    listed_done = store.list_simulations(db_path)
    assert listed_done[0]["status"] == "completed"
    assert listed_done[0]["metrics"]["total_trades"] == 2

    store.delete_simulation(db_path, sim_id)
    assert store.get_simulation(db_path, sim_id) is None
    assert store.list_simulations(db_path) == []
    conn = connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
    finally:
        conn.close()


def test_complete_is_idempotent(db_path) -> None:
    candles, dataset, strategy = _seed(db_path)
    config = SimulationConfig()
    sim_id = store.create_simulation(db_path, dataset_id=dataset["id"], strategy_id=strategy["id"], config=config)
    result = _result(candles, config, strategy["id"])
    store.complete_simulation(db_path, sim_id, result)
    store.complete_simulation(db_path, sim_id, result)
    done = store.get_simulation(db_path, sim_id)
    assert len(done["trades"]) == 2
    assert len(done["events"]) == 8


def test_missing_references_and_validation_errors(db_path) -> None:
    _candles, dataset, strategy = _seed(db_path)
    config = SimulationConfig()
    with pytest.raises(LookupError, match="Dataset"):
        store.create_simulation(db_path, dataset_id=9999, strategy_id=strategy["id"], config=config)
    with pytest.raises(LookupError, match="Strategy"):
        store.create_simulation(db_path, dataset_id=dataset["id"], strategy_id=9999, config=config)
    assert store.list_simulations(db_path) == []
    with pytest.raises(LookupError, match="Simulation"):
        store.complete_simulation(db_path, 9999, _result(_candles, config, strategy["id"]))
    with pytest.raises(LookupError, match="Simulation"):
        store.delete_simulation(db_path, 9999)
    assert store.get_simulation(db_path, 9999) is None
    with pytest.raises(ValueError, match="backtest"):
        store.create_simulation(
            db_path,
            dataset_id=dataset["id"],
            strategy_id=strategy["id"],
            config=SimulationConfig(mode="manual"),
        )
    assert store.list_simulations(db_path) == []


def test_strategy_used_by_simulation_cannot_be_deleted(db_path) -> None:
    candles, dataset, strategy = _seed(db_path)
    config = SimulationConfig()
    sim_id = store.create_simulation(db_path, dataset_id=dataset["id"], strategy_id=strategy["id"], config=config)
    store.complete_simulation(db_path, sim_id, _result(candles, config, strategy["id"]))
    with pytest.raises(ValueError, match="saved simulations"):
        repository.delete_strategy(db_path, strategy["id"])
    assert repository.get_strategy(db_path, strategy["id"]) is not None
