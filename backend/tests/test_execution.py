"""Execution and accounting tests: fills, spread/slippage, stops, metrics."""
from __future__ import annotations

from collections import Counter

import pytest

from app.domain.candles import Candle
from app.domain.datasets import generate_synthetic_eurusd
from app.domain.execution import (
    SimulationConfig,
    Trade,
    compute_metrics,
    config_to_dict,
    run_backtest,
)
from app.domain.strategy import Layer, StrategyDefinition
from tests.helpers import M15, bearish_setup_candles, bullish_setup_candles

BULL_STRATEGY = StrategyDefinition(
    "bullish", (Layer("H4", "bullish_engulfing"), Layer("M15", "bullish_engulfing"))
)
BEAR_STRATEGY = StrategyDefinition(
    "bearish", (Layer("H4", "bearish_engulfing"), Layer("M15", "bearish_engulfing"))
)
PIP = 0.0001
HALF_SPREAD = 1.0 * PIP / 2.0
SLIPPAGE = 0.2 * PIP


def _exit_candle(T: int, o: float, h: float, l: float, c: float) -> Candle:
    return Candle(T + 2 * M15, o, h, l, c, 1.0)


def _run(candles: list[Candle], strategy: StrategyDefinition, config: SimulationConfig | None = None):
    return run_backtest(candles, "M15", strategy, config or SimulationConfig(), strategy_id="s", simulation_id="sim")


def test_simulation_config_validation() -> None:
    SimulationConfig().validate()
    cases = [
        (dict(mode="manual"), "backtest"),
        (dict(symbol="GBPUSD"), "Unsupported symbol"),
        (dict(starting_balance=0), "starting_balance"),
        (dict(leverage=0), "leverage"),
        (dict(leverage=1001), "leverage"),
        (dict(sizing_pct=0), "sizing_pct"),
        (dict(sizing_pct=101), "sizing_pct"),
        (dict(spread_pips=-0.1), "spread_pips"),
        (dict(slippage_pips=-0.1), "slippage_pips"),
        (dict(max_trades_per_setup=0), "max_trades_per_setup"),
    ]
    for kwargs, fragment in cases:
        with pytest.raises(ValueError, match=fragment):
            SimulationConfig(**kwargs).validate()
    data = config_to_dict(SimulationConfig())
    assert data["leverage"] == 100.0 and data["symbol"] == "EURUSD"


def test_bullish_stop_loss_trade_accounting() -> None:
    candles, T = bullish_setup_candles()
    data = candles + [_exit_candle(T, 1.1070, 1.1080, 1.0980, 1.1000)]
    result = _run(data, BULL_STRATEGY)
    assert len(result.trades) == 1
    trade = result.trades[0]
    assert trade.direction == "bullish"
    assert trade.pattern == "bullish_engulfing"
    assert trade.timeframe == "M15"
    assert trade.entry_ts == T + 1800
    assert trade.exit_ts == T + 2700
    assert trade.entry_price == pytest.approx(1.1070 + HALF_SPREAD + SLIPPAGE)
    assert trade.exit_price == pytest.approx(1.0985 - HALF_SPREAD - SLIPPAGE)
    assert trade.stop_loss == 1.0985
    assert trade.exit_reason == "stop_loss"
    assert trade.notional == pytest.approx(10_000 * 100 * 0.01)
    assert trade.units == pytest.approx(trade.notional / trade.entry_price)
    expected_pnl = trade.units * (trade.exit_price - trade.entry_price)
    assert trade.pnl == pytest.approx(expected_pnl)
    assert trade.pnl < 0
    assert result.final_balance == pytest.approx(10_000 + trade.pnl)
    assert result.metrics["final_balance"] == pytest.approx(result.final_balance)
    assert result.metrics["total_trades"] == 1
    assert result.metrics["losing_trades"] == 1
    assert result.metrics["win_rate_pct"] == 0.0


def test_bullish_gap_through_stop_fills_at_open() -> None:
    candles, T = bullish_setup_candles()
    data = candles + [_exit_candle(T, 1.0950, 1.0960, 1.0940, 1.0955)]
    result = _run(data, BULL_STRATEGY)
    trade = result.trades[0]
    assert trade.exit_reason == "gap_stop"
    assert trade.exit_price == pytest.approx(1.0950 - HALF_SPREAD - SLIPPAGE)
    assert trade.exit_ts == T + 2700
    assert trade.exit_price < 1.0985


def test_stop_is_checked_before_intrabar_recovery() -> None:
    candles, T = bullish_setup_candles()
    # Dips through the stop then closes far above entry: must still exit at the stop.
    data = candles + [_exit_candle(T, 1.1070, 1.1200, 1.0980, 1.1180)]
    result = _run(data, BULL_STRATEGY)
    trade = result.trades[0]
    assert trade.exit_reason == "stop_loss"
    assert trade.exit_price == pytest.approx(1.0985 - HALF_SPREAD - SLIPPAGE)
    assert trade.pnl < 0


def test_bullish_end_of_data_exit() -> None:
    candles, T = bullish_setup_candles()
    data = candles + [_exit_candle(T, 1.1070, 1.1100, 1.1050, 1.1080)]
    result = _run(data, BULL_STRATEGY)
    trade = result.trades[0]
    assert trade.exit_reason == "end_of_data"
    assert trade.exit_price == pytest.approx(1.1080 - HALF_SPREAD - SLIPPAGE)
    assert trade.exit_ts == T + 2700
    assert trade.pnl > 0


def test_bullish_zero_cost_prices() -> None:
    candles, T = bullish_setup_candles()
    data = candles + [_exit_candle(T, 1.1070, 1.1080, 1.0980, 1.1000)]
    cfg = SimulationConfig(spread_pips=0.0, slippage_pips=0.0)
    trade = _run(data, BULL_STRATEGY, cfg).trades[0]
    assert trade.entry_price == pytest.approx(1.1070)
    assert trade.exit_price == pytest.approx(1.0985)
    assert trade.pnl == pytest.approx(trade.units * (1.0985 - 1.1070))


def test_sizing_and_leverage_scale_notional() -> None:
    candles, T = bullish_setup_candles()
    data = candles + [_exit_candle(T, 1.1070, 1.1100, 1.1050, 1.1080)]
    cfg = SimulationConfig(starting_balance=20_000.0, leverage=50.0, sizing_pct=0.5)
    trade = _run(data, BULL_STRATEGY, cfg).trades[0]
    assert trade.notional == pytest.approx(20_000.0 * 0.005 * 50.0)
    assert trade.units == pytest.approx(trade.notional / trade.entry_price)


def test_bearish_stop_loss_trade_accounting() -> None:
    candles, T = bearish_setup_candles()
    data = candles + [_exit_candle(T, 1.1060, 1.1075, 1.1050, 1.1060)]
    result = _run(data, BEAR_STRATEGY)
    trade = result.trades[0]
    assert trade.direction == "bearish"
    assert trade.entry_price == pytest.approx(1.0990 - HALF_SPREAD - SLIPPAGE)
    assert trade.exit_price == pytest.approx(1.1070 + HALF_SPREAD + SLIPPAGE)
    assert trade.stop_loss == 1.1070
    assert trade.exit_reason == "stop_loss"
    expected_pnl = trade.units * (trade.entry_price - trade.exit_price)
    assert trade.pnl == pytest.approx(expected_pnl)
    assert trade.pnl < 0


def test_bearish_end_of_data_exit_is_profitable() -> None:
    candles, T = bearish_setup_candles()
    data = candles + [_exit_candle(T, 1.1000, 1.1005, 1.0940, 1.0950)]
    trade = _run(data, BEAR_STRATEGY).trades[0]
    assert trade.exit_reason == "end_of_data"
    assert trade.exit_price == pytest.approx(1.0950 + HALF_SPREAD + SLIPPAGE)
    expected_pnl = trade.units * (trade.entry_price - trade.exit_price)
    assert trade.pnl == pytest.approx(expected_pnl)
    assert trade.pnl > 0


def _trade(pnl: float, entry_ts: int = 0, exit_ts: int = 3600) -> Trade:
    return Trade(
        setup_id="s",
        direction="bullish",
        entry_ts=entry_ts,
        entry_price=1.10,
        exit_ts=exit_ts,
        exit_price=1.11,
        stop_loss=1.09,
        units=1000.0,
        notional=1100.0,
        pnl=pnl,
        exit_reason="end_of_data",
        pattern="hammer",
        timeframe="M15",
    )


def test_compute_metrics_invariants() -> None:
    trades = [
        _trade(100.0, 0, 3600),
        _trade(-40.0, 3600, 10800),
        _trade(60.0, 10800, 12600),
    ]
    m = compute_metrics(trades, 10_000.0)
    assert m["total_trades"] == 3
    assert m["winning_trades"] == 2
    assert m["losing_trades"] == 1
    assert m["breakeven_trades"] == 0
    assert m["net_profit"] == pytest.approx(120.0)
    assert m["final_balance"] == pytest.approx(10_120.0)
    assert m["gross_profit"] == pytest.approx(160.0)
    assert m["gross_loss"] == pytest.approx(40.0)
    assert m["profit_factor"] == pytest.approx(4.0)
    assert m["win_rate_pct"] == pytest.approx(2 / 3 * 100.0)
    assert m["return_pct"] == pytest.approx(1.2)
    assert m["max_drawdown_abs"] == pytest.approx(40.0)
    assert m["max_drawdown_pct"] == pytest.approx(40.0 / 10_100.0 * 100.0)
    assert m["avg_winning_trade"] == pytest.approx(80.0)
    assert m["avg_losing_trade"] == pytest.approx(-40.0)
    assert m["avg_r_multiple"] == pytest.approx(4.0)
    assert m["avg_trade_duration_seconds"] == pytest.approx(4200.0)


def test_compute_metrics_edge_cases() -> None:
    empty = compute_metrics([], 5_000.0)
    assert empty["total_trades"] == 0
    assert empty["profit_factor"] == 0.0
    assert empty["final_balance"] == pytest.approx(5_000.0)
    assert empty["max_drawdown_abs"] == 0.0
    assert empty["win_rate_pct"] == 0.0

    winners_only = compute_metrics([_trade(10.0)], 1_000.0)
    assert winners_only["profit_factor"] is None
    assert winners_only["gross_loss"] == 0.0

    losers_only = compute_metrics([_trade(-10.0)], 1_000.0)
    assert losers_only["profit_factor"] == 0.0
    assert losers_only["max_drawdown_abs"] == pytest.approx(10.0)
    assert losers_only["win_rate_pct"] == 0.0


def test_golden_synthetic_scenario_is_deterministic() -> None:
    candles = generate_synthetic_eurusd(seed=42, days=5)
    cfg = SimulationConfig()
    first = run_backtest(candles, "M15", BULL_STRATEGY, cfg, strategy_id="s", simulation_id="sim")
    second = run_backtest(candles, "M15", BULL_STRATEGY, cfg, strategy_id="s", simulation_id="sim")

    assert len(first.signals) == 2
    assert len(first.events) == 8
    assert len(first.trades) == 2
    assert first.final_balance == pytest.approx(9984.159900240396, abs=1e-6)
    assert first.metrics["final_balance"] == pytest.approx(first.final_balance, abs=1e-6)
    assert first.metrics["net_profit"] == pytest.approx(first.final_balance - 10_000.0, abs=1e-6)
    assert first.metrics["final_balance"] == pytest.approx(
        cfg.starting_balance + sum(t.pnl for t in first.trades), abs=1e-6
    )
    assert first.trades == second.trades
    assert first.events == second.events
    assert first.signals == second.signals
    assert first.metrics == second.metrics

    signal_times = {s.signal_ts for s in first.signals}
    for prev, cur in zip(first.trades, first.trades[1:]):
        assert cur.entry_ts >= prev.exit_ts  # one open position at a time
    for trade in first.trades:
        assert trade.entry_ts in signal_times
        assert trade.exit_ts > trade.entry_ts
        assert trade.exit_reason in {"stop_loss", "gap_stop", "end_of_data"}
    counts = Counter(t.setup_id for t in first.trades)
    assert max(counts.values()) <= cfg.max_trades_per_setup
    assert all(s.signal_ts for s in first.signals)
