# Engine Contract

This document defines the exact deterministic rules implemented by `backend/app/domain/`. Every rule below is covered by the pytest suite. When code and this document disagree, the tests and code are the source of truth and this document must be updated.

## 1. Conventions

- **Time**: all timestamps are integer UTC epoch seconds at the candle **open** time. A candle with timeframe duration `D` closes at `ts + D`.
- **Visibility**: only completed candles are ever evaluated. A higher-timeframe candle becomes visible at its close time. A partially formed higher-timeframe candle is never exposed.
- **Instrument**: EUR/USD (`EURUSD`), `pip_size = 0.0001`, base currency EUR, quote/account currency USD.
- **Timeframes**: `M5 = 300`, `M15 = 900`, `M30 = 1800`, `H1 = 3600`, `H4 = 14400`, `D1 = 86400` seconds. Ascending rank: M5 < M15 < M30 < H1 < H4 < D1.
- **Candle validation**: `high >= low`, `high >= max(open, close)`, `low <= min(open, close)`, all prices `> 0`, `volume >= 0` when present.
- **Base data timeframe**: datasets store their own timeframe (M15 for the synthetic generator and the starter UI). Aggregation and cascade layers must be at or above the base timeframe.

## 2. Synthetic data (`domain/datasets.py`)

`generate_synthetic_eurusd(seed, days, start, start_price)`:

- Uses Python's `random.Random(seed)`; draws are consumed in a fixed order, so outputs are identical across runs and platforms for the same Python version.
- Starts at `start` (UTC), setting the clock to 00:00 UTC of that day. Saturday and Sunday are skipped entirely.
- Each business day produces 96 M15 bars starting at 00:00 UTC (24-hour day).
- Per-bar logic uses session multipliers: `1.6` for 07:00–17:00 UTC (hours 7–16), `1.0` for 12:00–21:00 (hours 12–20), `0.45` otherwise. When both overlap, 1.6 applies.
- Price path: `open = previous close` (initial `start_price`), `price *= 1 + gauss(0, 0.00055 * session)`, `close = round(price, 5)`.
- Wicks: `noise = abs(gauss(0, 0.00035 * session))`; high adds `noise * (0.6 + random())`, low subtracts `noise * (0.6 + random())`; prices rounded to 5 decimals and clamped (`price >= 0.5`, `low >= 0.00001`), then `high = max(high, open, close)`, `low = min(low, open, close)`.
- Volume: `round(400 + random() * 1200 + session * 300, 2)`.
- `days` must be between 1 and 365.

## 3. CSV import and hashing (`domain/datasets.py`)

- `parse_csv(csv_text, timeframe)` requires columns `timestamp, open, high, low, close` (case-insensitive, optional `volume`). All row problems are collected (up to 100) and raised together as `DatasetValidationError.errors`.
- Accepted timestamps: numeric epoch seconds, or ISO-8601-like strings (`Z`, offsets, or naive treated as UTC), plus `YYYY-MM-DD HH:MM[:SS]` and `YYYY/MM/DD HH:MM:SS`.
- Rows must be strictly non-decreasing in time; duplicate timestamps are rejected.
- Gaps: for consecutive candles with `diff = cur.ts - prev.ts > duration(timeframe)`, `missing_intervals = floor(diff / duration) - 1`; the first 100 gaps are reported with `from_ts`, `to_ts`, `missing_intervals`, `seconds`.
- Dataset hash `sha256`: over lines `"{ts},{open:.8f},{high:.8f},{low:.8f},{close:.8f},{volume_or_empty}\n"` in candle order, where volume is formatted `{v:.8f}` or empty when absent.

## 4. Aggregation (`domain/aggregation.py`)

`aggregate_candles(base_candles, base_tf, target_tf)`:

- Base timestamps must be aligned to `base_tf` (`ts % base_sec == 0`).
- Bucket timestamp: `ts - (ts % target_sec)` (UTC epoch alignment; H4 at 00/04/08/12/16/20 UTC; D1 at 00:00 UTC).
- Candles must be non-decreasing in bucket timestamp, otherwise `ValueError`.
- Per bucket: `open` = first candle open, `high` = max high, `low` = min low, `close` = last candle close, `volume` = sum if all volumes present else `None`.
- **No partial candles**: if the last bucket's close time (`bucket_ts + target_sec`) is greater than the last base candle's close time (`last.ts + base_sec`), that bucket is dropped.
- Same timeframe returns a shallow copy. Aggregating to a lower timeframe raises `ValueError`.

## 5. Candlestick patterns (`domain/patterns.py`, `config.PatternParams`)

Definitions (using `body = |close - open|`, `range = high - low`, `upper = high - max(open, close)`, `lower = min(open, close) - low`). Zero-range or zero-body candles never match hammer, shooting star, pin bars, engulfing, or doji.

| Pattern | Direction | Candles | Rule |
| --- | --- | --- | --- |
| `bullish_engulfing` | bullish | 2 | Previous bearish, current bullish; `cur.open <= prev.close + 1e-9`, `cur.close >= prev.open - 1e-9`, `body(cur) >= body(prev) - 1e-9`. |
| `bearish_engulfing` | bearish | 2 | Previous bullish, current bearish; `cur.open >= prev.close - 1e-9`, `cur.close <= prev.open + 1e-9`, `body(cur) >= body(prev) - 1e-9`. |
| `hammer` | bullish | 1 | Bullish; `body <= 0.35 * range`; `lower >= 2 * body`; `upper <= 0.25 * range`. |
| `shooting_star` | bearish | 1 | Bearish; `body <= 0.35 * range`; `upper >= 2 * body`; `lower <= 0.25 * range`. |
| `bullish_pin_bar` | bullish | 1 | Bullish; `body <= 0.35 * range`; `lower >= 2 * body`; `lower >= 0.50 * range`; `upper <= 0.15 * range`. |
| `bearish_pin_bar` | bearish | 1 | Bearish; `body <= 0.35 * range`; `upper >= 2 * body`; `upper >= 0.50 * range`; `lower <= 0.15 * range`. |
| `doji` | neutral | 1 | `range > 0` and `body <= 0.10 * range`. Neutral: rejected as a directional strategy layer. |

Other rules:

- `detect_pattern(candles, index, name)` looks only at completed candles up to `index`; for 2-candle patterns `index` is the confirming candle and `index - 1` the prior candle.
- **Pattern stop-loss** (`pattern_stop_loss`): over **all** candles used by the final confirming pattern (`candles[index - n + 1 : index + 1]` including wicks), bullish returns the minimum low, bearish returns the maximum high.
- `validate_pattern_for_direction`: rejects unknown names, neutral patterns, and patterns whose direction differs from the strategy direction.

## 6. Cascade strategy state machine (`domain/strategy.py`)

### Validation

- `direction` is `"bullish"` or `"bearish"`.
- Exactly 2 or 3 layers.
- Each layer timeframe is a known timeframe, strictly lower than the previous layer.
- Each layer pattern exists and matches the strategy direction (neutral patterns rejected).
- Every layer timeframe must be at or above the base data timeframe.
- Base candles must be strictly ascending by timestamp.

### Timeline

Candles across the base timeframe and all layer timeframes are processed in one global timeline ordered by:

1. `close_time` ascending,
2. timeframe duration ascending (lower timeframe first on ties),
3. timeframe name ascending.

The higher-timeframe series are built by aggregation of base candles, so partial higher-timeframe candles are absent.

### State transitions

- **One active setup at a time** (starter build).
- **Layer 1**: when a candle of `layers[0].timeframe` closes and matches `layers[0].pattern`, a setup opens:
  - `setup_id = "{simulation_id}:{strategy_id}:{layers[0].timeframe}:{candle.ts}"` (candle open timestamp),
  - `confirmed_at = close_time`,
  - `expiry = close_time + duration(layers[0].timeframe)`,
  - events: `setup_opened`, then `monitoring_window_opened`.
- **Expiry**: when a candle of the expiry timeframe closes at `close_time >= expiry` while the setup is still active, it is dropped and a `setup_expired` event is emitted. Because lower timeframes are processed first at equal close times, a lower-timeframe layer can still confirm at exactly `close_time == expiry` before the expiry check runs.
- **Next layers**: an active setup confirms its next layer when a candle of that layer's timeframe closes with `confirmed_at < close_time <= expiry` and matches that layer's pattern. A `layer_confirmed` event is emitted.
  - If it was the final layer: a signal is produced at `close_time` with:
    - `entry_price` = confirming candle close (raw, before execution costs),
    - `stop_loss` = pattern stop-loss over the final pattern's candles (wick extremes),
    - `confirmations` = ordered list of all layer confirmations,
    - events: `signal_generated`, setup closes.
  - Otherwise: `confirmed_at = close_time`, `expiry = close_time + duration(this layer's timeframe)`, and a new `monitoring_window_opened` event is emitted.

Event ordering for a signal is therefore: `setup_opened`, `monitoring_window_opened`, `layer_confirmed`, `signal_generated` (with intermediate confirmations between).

No look-ahead guarantee: results for a given time interval depend only on candles that closed at or before the end of that interval. Appending future candles or truncating candles after an instant cannot change earlier events or signals.

## 7. Execution and virtual accounting (`domain/execution.py`)

### Configuration (`SimulationConfig`)

- `starting_balance > 0` (default `10,000` USD)
- `1 <= leverage <= 1000` (default `100`)
- `0 < sizing_pct <= 100` (default `1.0`, percent of current balance)
- `spread_pips >= 0` (default `1.0`), `slippage_pips >= 0` (default `0.2`)
- `max_trades_per_setup >= 1` (default `1`)
- `mode == "backtest"` in this starter build
- `symbol` must exist in `SYMBOL_SPECS` (`EURUSD` only).

### Order of processing

- Signals are processed sorted by `(signal_ts, setup_id)`.
- Before each signal, any open position is advanced through base candles whose close time `<= signal_ts`; the open position is closed if its stop was touched in one of those candles.
- A signal is skipped if a position is already open (one position at a time in the starter build), if the setup already reached `max_trades_per_setup`, if balance `<= 0`, or if the stop is on the wrong side of the entry (bullish requires `stop < entry`; bearish requires `stop > entry`).

### Fills

Let `half_spread = spread_pips * pip_size / 2` and `slippage = slippage_pips * pip_size`. Adverse fills:

- Bullish entry: `raw + half_spread + slippage`; exit: `raw - half_spread - slippage`.
- Bearish entry: `raw - half_spread - slippage`; exit: `raw + half_spread + slippage`.

Position sizing at entry (using current balance):

- `margin = balance * (sizing_pct / 100)`
- `notional = margin * leverage`
- `units = notional / entry_price`

Scanning for exits starts at the first base candle whose **open** timestamp is `>= signal_ts` (i.e. the candle after the confirming candle; the confirming candle itself cannot trigger an exit).

Stop evaluation per base candle:

- Bullish: if `candle.open <= stop` → fill raw at `candle.open` (`exit_reason = "gap_stop"`); else if `candle.low <= stop` → fill raw at `stop` (`"stop_loss"`).
- Bearish: if `candle.open >= stop` → fill raw at `candle.open` (`"gap_stop"`); else if `candle.high >= stop` → fill raw at `stop` (`"stop_loss"`).
- The stop is evaluated before anything else inside the candle (stop wins over any favourable intrabar move; no take-profit exists in this starter build).
- If the position is still open after all candles, it is closed at the last candle's close with adverse costs (`exit_reason = "end_of_data"`, `exit_ts = last.ts + base_duration`).

### PnL and balance

- Bullish: `pnl = units * (exit_price - entry_price)`.
- Bearish: `pnl = units * (entry_price - exit_price)`.
- `balance` starts at `starting_balance` and is updated by `pnl` on each close (no compounding within an open trade; sizing uses the balance at entry).
- `final_balance = starting_balance + Σ pnl` (floating-point summation order may differ from `metrics.final_balance` by ~1e-12).

## 8. Metrics (`compute_metrics`)

Computed over closed trades in order; `starting_balance` is the configured starting balance:

- `total_trades`, `winning_trades` (`pnl > 0`), `losing_trades` (`pnl < 0`), `breakeven_trades` (`pnl == 0`)
- `win_rate_pct = winning_trades / total_trades * 100` (0 when no trades)
- `net_profit = Σ pnl`; `final_balance = starting_balance + net_profit`
- `gross_profit = Σ pnl over winners`; `gross_loss = |Σ pnl over losers|`
- `profit_factor`: `0.0` if no trades; `None` (JSON `null`, meaning infinite) if `gross_loss == 0` and `gross_profit > 0`; `0.0` if both are zero; otherwise `gross_profit / gross_loss`
- `return_pct = net_profit / starting_balance * 100`
- `max_drawdown_abs` / `max_drawdown_pct`: peak-to-trough on the **closed-trade** balance curve starting at `starting_balance`; percentage is relative to the running peak balance
- `avg_winning_trade = gross_profit / winning_trades`; `avg_losing_trade = Σ loser pnl / losing_trades`
- `avg_r_multiple`: mean of `pnl / initial_risk` over trades with `initial_risk > 0`, where `initial_risk = |entry_price - stop_loss| * units`
- `avg_trade_duration_seconds`: mean of `exit_ts - entry_ts` (entry time is the signal close time; exit time is the exit candle's close time)

## 9. Determinism and persisted provenance

- Engine modules have no randomness, clock reads, network or I/O. The only randomness is the seeded synthetic generator.
- Each dataset stores `sha256` (candle hash), row count, start/end timestamps, gap summary, source (`synthetic` / `csv_import`), symbol and timeframe.
- Each strategy stores its direction and ordered layers.
- Each simulation stores the full config JSON, metrics JSON, status (`running` while executing, `completed` only after trades/events/metrics are written in one transaction), and all trades and events.
- Golden check: seed `42`, 5 synthetic days, strategy `H4 bullish_engulfing → M15 bullish_engulfing`, default config → 2 trades, 8 events, final balance `9984.159900240396`.
