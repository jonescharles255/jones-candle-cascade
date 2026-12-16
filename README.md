# Jones Candle Cascade

A deterministic multi-timeframe candlestick strategy lab and virtual forex trading simulator, starting with EUR/USD.

## Disclaimer

**Educational use only.** Jones Candle Cascade is a market-replay and strategy-research simulator. It ships with synthetic EUR/USD data, accepts user-imported CSV files, uses **virtual funds only**, and never connects to a live broker or real account. It does not use AI, machine learning, or LLMs, and nothing in this project is financial advice.

## What this starter build does

- Generates reproducible synthetic EUR/USD M15 candles (seed, day count, start time, start price). The same inputs always produce identical candles; weekends are skipped.
- Imports OHLC CSV files with strict validation (columns, numeric checks, OHLC consistency, duplicates, ordering) and reports all row errors plus gaps.
- Aggregates completed base candles into higher timeframes (M5, M15, M30, H1, H4, D1) aligned to UTC, never exposing a partially formed higher-timeframe candle.
- Detects 7 deterministic candlestick pattern variants: bullish/bearish engulfing, hammer, shooting star, bullish/bearish pin bar, and doji (neutral, excluded from directional layers).
- Evaluates a 2- or 3-layer cascade strategy across timeframes: a completed higher-timeframe pattern opens a setup and a monitoring window; each lower-timeframe layer must confirm inside that window. Setups expire when the window closes.
- Runs a deterministic backtest with one open position at a time, percentage-of-balance sizing, leverage, spread and slippage, pattern-wick stop-losses, gap-through-stop fills at the open, and per-setup trade limits.
- Persists datasets, strategies, simulations, trades, events and metrics in SQLite.
- Provides a minimal React + TypeScript UI for datasets, strategies, backtests and results.

## Tech stack

- Python 3.12, FastAPI, Pydantic, SQLite (standard library `sqlite3`)
- React 18 + TypeScript + Vite
- Pytest (with FastAPI `TestClient`)

## Architecture

```
backend/
  app/
    config.py            timeframes, pattern thresholds, symbol specs
    db.py                SQLite schema and connections
    repository.py        dataset and strategy persistence
    simulation_store.py  simulation, trade and event persistence
    main.py              FastAPI application
    domain/
      candles.py         Candle value object
      patterns.py        pattern detection and pattern stop-loss
      aggregation.py     base -> higher timeframe aggregation
      strategy.py        cascade state machine
      execution.py       virtual execution engine, accounting and metrics
      datasets.py        synthetic generator, CSV validation, hashing
  tests/                 pytest suite
frontend/
  src/                   React + TypeScript UI (Vite)
docs/
  ENGINE_CONTRACT.md     exact rules: patterns, cascade, execution, metrics
```

The engine in `backend/app/domain/` is pure Python and has no I/O, randomness, clock or network dependency. The API layer and SQLite persistence wrap it.

## Getting started

Prerequisites: Python 3.12+, Node.js 20+ and npm.

### 1. Backend

From the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload --app-dir backend
```

- API base: `http://127.0.0.1:8000`
- Interactive API docs: `http://127.0.0.1:8000/docs`
- The SQLite database defaults to `backend/data/jcc.db`. Override with the `JCC_DB_PATH` environment variable.

### 2. Frontend

In a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api` requests to `http://127.0.0.1:8000`.

To typecheck and build the production bundle:

```powershell
cd frontend
npm run build
```

### 3. Tests

From the repository root:

```powershell
python -m pytest
```

The suite covers crafted-candle pattern detection, aggregation boundaries, CSV validation, synthetic data determinism, cascade validation/expiry/no-look-ahead (including every prefix of a crafted scenario and appended future data), execution fills and accounting, metrics invariants, persistence, API endpoints, and a pinned golden synthetic scenario.

## Using the application

1. **Datasets** — generate a synthetic EUR/USD M15 dataset (for example seed `42`, `5` days) or import a CSV. You can also call `POST /api/datasets/synthetic` directly.
2. **Strategies** — create a bullish or bearish cascade. Layers run strictly from higher to lower timeframe and must use patterns matching the strategy direction. Example: H4 Bullish Engulfing → M15 Bullish Engulfing.
3. **Backtest** — choose the dataset, strategy, starting balance, leverage (1–1000), sizing percent, spread, slippage and max trades per setup; run it.
4. **Results** — inspect metrics, trades (entry/exit times and prices, stop-loss, exit reason, P/L) and the cascade event timeline.

On the 5-day synthetic dataset with seed `42` and the example H4 → M15 bullish engulfing strategy at default settings, the pinned golden result is 2 trades, 8 events and a final balance of `9984.159900240396` from a `10,000` starting balance. A 3-day dataset with the same seed and strategy produces 0 trades.

## API overview

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/health` | Health check |
| GET | `/api/meta` | Timeframes, patterns and symbol specs |
| GET | `/api/datasets` | List datasets |
| POST | `/api/datasets/synthetic` | Generate a synthetic dataset |
| POST | `/api/datasets/import` | Import CSV from JSON `csv_text` |
| POST | `/api/datasets/import-file` | Import CSV as a multipart file upload |
| GET | `/api/datasets/{id}` | Dataset details and gaps |
| GET | `/api/datasets/{id}/candles` | Candles (aggregated to `timeframe`, with `limit`/`offset`) |
| GET/POST | `/api/strategies` | List / create strategies |
| GET/PUT/DELETE | `/api/strategies/{id}` | Read / update / delete a strategy |
| GET/POST | `/api/simulations` | List summaries / run and save a backtest |
| GET/DELETE | `/api/simulations/{id}` | Full result (trades, events, metrics) / delete |

## Engine contract

The exact, checkable rules live in [`docs/ENGINE_CONTRACT.md`](docs/ENGINE_CONTRACT.md). Key points:

- All timestamps are UTC epoch seconds at the candle **open**; candles become visible only at their close time.
- Higher-timeframe candles are aligned to the UTC epoch (H4 boundaries at 00:00, 04:00, 08:00, …; D1 at 00:00 UTC) and partial candles are never emitted.
- A layer-1 pattern that closes at `T` opens a setup with a monitoring window `[T, T + duration(first_layer_timeframe)]`. Each next layer must print its selected pattern at a candle close in `(confirmed_at, expiry]`.
- When two candles close at the same instant, the lower timeframe is processed first, so the final candle of a window can still confirm before the setup expires.
- The signal entry is the close of the final confirming candle; the stop-loss is the lowest low (bullish) or highest high (bearish) including wicks across **all** candles of the final confirming pattern.
- Entry fills adversely by half the spread plus slippage. Stops fill at the stop price, or at the candle open if the market gaps through it. If both a stop and a favourable move occur inside one base candle, the stop wins.
- `margin = balance × sizing%`, `notional = margin × leverage`, `units = notional / entry_price`, `pnl = units × (exit − entry)` for longs (`entry − exit` for shorts).
- Each setup has a deterministic ID `{simulation_id}:{strategy_id}:{first_timeframe}:{first_candle_open_ts}` and is limited by `max_trades_per_setup`.

## Starter build limitations

This is the starter vertical slice. The following are intentionally out of scope for now and planned as later milestones:

- Forward-only replay with daily restart attempts
- Manual and automatic simulation modes (the `mode` field currently accepts `backtest` only)
- Multiple concurrent positions, margin monitoring, margin calls and liquidation
- Strategy comparison and advanced performance analytics
- Persistent test coverage for the UI (Playwright) and large-scale performance benchmarks
- Additional instruments beyond EUR/USD (symbol specs are isolated in `config.py` ready to extend)

## License

MIT — see [LICENSE](LICENSE).
