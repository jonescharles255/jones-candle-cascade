"""Deterministic virtual execution and backtest engine (starter: one position at a time)."""
from __future__ import annotations

from bisect import bisect_left
from collections import Counter
from dataclasses import asdict, dataclass

from ..config import SYMBOL_SPECS, TIMEFRAMES
from .candles import Candle
from .strategy import StrategyDefinition, StrategyEvent, StrategySignal, evaluate_strategy


@dataclass(frozen=True)
class SimulationConfig:
    starting_balance: float = 10_000.0
    leverage: float = 100.0
    sizing_pct: float = 1.0
    spread_pips: float = 1.0
    slippage_pips: float = 0.2
    max_trades_per_setup: int = 1
    mode: str = "backtest"
    symbol: str = "EURUSD"

    def validate(self) -> None:
        if self.mode != "backtest":
            raise ValueError("This starter build supports backtest mode only")
        if self.symbol not in SYMBOL_SPECS:
            raise ValueError(f"Unsupported symbol: {self.symbol}")
        if self.starting_balance <= 0:
            raise ValueError("starting_balance must be greater than 0")
        if not 1 <= self.leverage <= 1000:
            raise ValueError("leverage must be between 1 and 1000")
        if not 0 < self.sizing_pct <= 100:
            raise ValueError("sizing_pct must be greater than 0 and at most 100")
        if self.spread_pips < 0:
            raise ValueError("spread_pips cannot be negative")
        if self.slippage_pips < 0:
            raise ValueError("slippage_pips cannot be negative")
        if self.max_trades_per_setup < 1:
            raise ValueError("max_trades_per_setup must be at least 1")


@dataclass(frozen=True)
class Trade:
    setup_id: str
    direction: str
    entry_ts: int
    entry_price: float
    exit_ts: int
    exit_price: float
    stop_loss: float
    units: float
    notional: float
    pnl: float
    exit_reason: str
    pattern: str
    timeframe: str


@dataclass
class BacktestResult:
    trades: list[Trade]
    events: list[StrategyEvent]
    signals: list[StrategySignal]
    metrics: dict
    final_balance: float
    config: SimulationConfig


def _adverse_entry(raw_price: float, direction: str, half_spread: float, slippage: float) -> float:
    if direction == "bullish":
        return raw_price + half_spread + slippage
    return raw_price - half_spread - slippage


def _adverse_exit(raw_price: float, direction: str, half_spread: float, slippage: float) -> float:
    if direction == "bullish":
        return raw_price - half_spread - slippage
    return raw_price + half_spread + slippage


def _stop_fill(candle: Candle, direction: str, stop_loss: float) -> tuple[float, str] | None:
    """Return (raw fill price, reason) if the stop is touched in this candle.

    Gaps through the stop fill at the candle open, never at an impossible price.
    """
    if direction == "bullish":
        if candle.open <= stop_loss:
            return candle.open, "gap_stop"
        if candle.low <= stop_loss:
            return stop_loss, "stop_loss"
    else:
        if candle.open >= stop_loss:
            return candle.open, "gap_stop"
        if candle.high >= stop_loss:
            return stop_loss, "stop_loss"
    return None


def compute_metrics(trades: list[Trade], starting_balance: float) -> dict:
    total = len(trades)
    wins = [t for t in trades if t.pnl > 0]
    losses = [t for t in trades if t.pnl < 0]
    break_even = [t for t in trades if t.pnl == 0]
    gross_profit = sum(t.pnl for t in wins)
    gross_loss = abs(sum(t.pnl for t in losses))
    net_profit = sum(t.pnl for t in trades)
    final_balance = starting_balance + net_profit

    if total == 0:
        profit_factor: float | None = 0.0
    elif gross_loss == 0:
        profit_factor = None if gross_profit > 0 else 0.0
    else:
        profit_factor = gross_profit / gross_loss

    # Peak-to-trough drawdown on the closed-trade balance curve.
    equity = starting_balance
    peak = starting_balance
    max_dd_abs = 0.0
    max_dd_pct = 0.0
    for t in trades:
        equity += t.pnl
        peak = max(peak, equity)
        dd = peak - equity
        if dd > max_dd_abs:
            max_dd_abs = dd
            max_dd_pct = (dd / peak * 100.0) if peak > 0 else 0.0

    r_multiples: list[float] = []
    for t in trades:
        initial_risk = abs(t.entry_price - t.stop_loss) * t.units
        if initial_risk > 0:
            r_multiples.append(t.pnl / initial_risk)

    return {
        "total_trades": total,
        "winning_trades": len(wins),
        "losing_trades": len(losses),
        "breakeven_trades": len(break_even),
        "win_rate_pct": (len(wins) / total * 100.0) if total else 0.0,
        "net_profit": net_profit,
        "gross_profit": gross_profit,
        "gross_loss": gross_loss,
        "profit_factor": profit_factor,
        "final_balance": final_balance,
        "return_pct": (net_profit / starting_balance * 100.0) if starting_balance else 0.0,
        "max_drawdown_abs": max_dd_abs,
        "max_drawdown_pct": max_dd_pct,
        "avg_winning_trade": (gross_profit / len(wins)) if wins else 0.0,
        "avg_losing_trade": (sum(t.pnl for t in losses) / len(losses)) if losses else 0.0,
        "avg_r_multiple": (sum(r_multiples) / len(r_multiples)) if r_multiples else 0.0,
        "avg_trade_duration_seconds": (
            sum(t.exit_ts - t.entry_ts for t in trades) / total if total else 0.0
        ),
    }


def run_backtest(
    base_candles: list[Candle],
    base_tf: str,
    strategy: StrategyDefinition,
    config: SimulationConfig,
    strategy_id: int | str = "strategy",
    simulation_id: int | str = "sim",
) -> BacktestResult:
    config.validate()
    if base_tf not in TIMEFRAMES:
        raise ValueError(f"Unknown base timeframe: {base_tf}")
    spec = SYMBOL_SPECS[config.symbol]
    pip = float(spec["pip_size"])
    half_spread = config.spread_pips * pip / 2.0
    slippage = config.slippage_pips * pip
    base_sec = TIMEFRAMES[base_tf]

    signals, events = evaluate_strategy(
        base_candles,
        base_tf,
        strategy,
        strategy_id=strategy_id,
        simulation_id=simulation_id,
    )
    signals = sorted(signals, key=lambda s: (s.signal_ts, s.setup_id))
    ts_index = [c.ts for c in base_candles]

    balance = config.starting_balance
    trades: list[Trade] = []
    trades_per_setup: Counter[str] = Counter()
    cursor = 0
    open_pos: dict | None = None

    def scan_until(limit_ts: int | None) -> None:
        """Advance the open position through base candles up to a close-time limit."""
        nonlocal cursor, open_pos, balance
        while open_pos is not None and cursor < len(base_candles):
            candle = base_candles[cursor]
            close_time = candle.ts + base_sec
            if limit_ts is not None and close_time > limit_ts:
                break
            cursor += 1
            fill = _stop_fill(candle, open_pos["direction"], open_pos["stop_loss"])
            if fill is None:
                continue
            raw_price, reason = fill
            exit_price = _adverse_exit(raw_price, open_pos["direction"], half_spread, slippage)
            if open_pos["direction"] == "bullish":
                pnl = open_pos["units"] * (exit_price - open_pos["entry_price"])
            else:
                pnl = open_pos["units"] * (open_pos["entry_price"] - exit_price)
            trades.append(Trade(
                setup_id=open_pos["setup_id"],
                direction=open_pos["direction"],
                entry_ts=open_pos["entry_ts"],
                entry_price=open_pos["entry_price"],
                exit_ts=close_time,
                exit_price=exit_price,
                stop_loss=open_pos["stop_loss"],
                units=open_pos["units"],
                notional=open_pos["notional"],
                pnl=pnl,
                exit_reason=reason,
                pattern=open_pos["pattern"],
                timeframe=open_pos["timeframe"],
            ))
            balance += pnl
            open_pos = None

    def close_at_end() -> None:
        nonlocal open_pos, balance
        if open_pos is None:
            return
        last = base_candles[-1]
        raw_exit = last.close
        exit_price = _adverse_exit(raw_exit, open_pos["direction"], half_spread, slippage)
        if open_pos["direction"] == "bullish":
            pnl = open_pos["units"] * (exit_price - open_pos["entry_price"])
        else:
            pnl = open_pos["units"] * (open_pos["entry_price"] - exit_price)
        trades.append(Trade(
            setup_id=open_pos["setup_id"],
            direction=open_pos["direction"],
            entry_ts=open_pos["entry_ts"],
            entry_price=open_pos["entry_price"],
            exit_ts=last.ts + base_sec,
            exit_price=exit_price,
            stop_loss=open_pos["stop_loss"],
            units=open_pos["units"],
            notional=open_pos["notional"],
            pnl=pnl,
            exit_reason="end_of_data",
            pattern=open_pos["pattern"],
            timeframe=open_pos["timeframe"],
        ))
        balance += pnl
        open_pos = None

    for signal in signals:
        # First let any already-open position reach this signal's timestamp.
        scan_until(signal.signal_ts)
        if open_pos is not None:
            # Starter build allows one open position at a time.
            continue
        if trades_per_setup[signal.setup_id] >= config.max_trades_per_setup:
            continue
        if balance <= 0:
            continue
        if signal.direction == "bullish" and signal.stop_loss >= signal.entry_price:
            continue
        if signal.direction == "bearish" and signal.stop_loss <= signal.entry_price:
            continue

        margin = balance * (config.sizing_pct / 100.0)
        if margin <= 0 or margin > balance:
            continue
        raw_entry = signal.entry_price
        entry_price = _adverse_entry(raw_entry, signal.direction, half_spread, slippage)
        notional = margin * config.leverage
        if entry_price <= 0:
            continue
        units = notional / entry_price
        trades_per_setup[signal.setup_id] += 1
        open_pos = {
            "setup_id": signal.setup_id,
            "direction": signal.direction,
            "entry_ts": signal.signal_ts,
            "entry_price": entry_price,
            "stop_loss": signal.stop_loss,
            "units": units,
            "notional": notional,
            "pattern": signal.confirming_pattern,
            "timeframe": signal.confirming_timeframe,
        }
        # Start scanning from the first base candle whose open is at/after the entry time.
        cursor = max(cursor, bisect_left(ts_index, signal.signal_ts))

    scan_until(None)
    close_at_end()

    metrics = compute_metrics(trades, config.starting_balance)
    return BacktestResult(
        trades=trades,
        events=events,
        signals=signals,
        metrics=metrics,
        final_balance=balance,
        config=config,
    )


def config_to_dict(config: SimulationConfig) -> dict:
    return asdict(config)
