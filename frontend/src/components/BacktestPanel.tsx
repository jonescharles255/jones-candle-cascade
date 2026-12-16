import { FormEvent, useEffect, useState } from "react";
import { api, Dataset, Simulation, Strategy } from "../api";
import { errorMessage } from "../format";

interface Props {
  datasets: Dataset[];
  strategies: Strategy[];
  onRun: (simulation: Simulation) => Promise<void>;
}

export default function BacktestPanel({ datasets, strategies, onRun }: Props) {
  const [datasetId, setDatasetId] = useState("");
  const [strategyId, setStrategyId] = useState("");
  const [startingBalance, setStartingBalance] = useState("10000");
  const [leverage, setLeverage] = useState("100");
  const [sizingPct, setSizingPct] = useState("1");
  const [spreadPips, setSpreadPips] = useState("1");
  const [slippagePips, setSlippagePips] = useState("0.2");
  const [maxTrades, setMaxTrades] = useState("1");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (datasets.length && !datasets.some((d) => String(d.id) === datasetId)) {
      setDatasetId(String(datasets[0].id));
    }
  }, [datasets, datasetId]);

  useEffect(() => {
    if (strategies.length && !strategies.some((s) => String(s.id) === strategyId)) {
      setStrategyId(String(strategies[0].id));
    }
  }, [strategies, strategyId]);

  const selectedDataset = datasets.find((d) => String(d.id) === datasetId);
  const selectedStrategy = strategies.find((s) => String(s.id) === strategyId);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const simulation = await api.createSimulation({
        dataset_id: Number(datasetId),
        strategy_id: Number(strategyId),
        starting_balance: Number(startingBalance),
        leverage: Number(leverage),
        sizing_pct: Number(sizingPct),
        spread_pips: Number(spreadPips),
        slippage_pips: Number(slippagePips),
        max_trades_per_setup: Number(maxTrades),
      });
      await onRun(simulation);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  const missing = datasets.length === 0 || strategies.length === 0;

  return (
    <div className="grid-2">
      <section className="card">
        <h2>Run backtest</h2>
        <p className="muted">
          Backtest mode (starter build): one open position at a time, entry at the confirming candle
          close with adverse spread and slippage, stop-loss from the final confirming pattern wick,
          and position sizing as a percentage of current balance multiplied by leverage.
        </p>
        {missing && (
          <div className="alert warn">
            Create at least one dataset and one strategy before running a backtest.
          </div>
        )}
        <form onSubmit={submit} className="form-grid">
          <label>
            Dataset
            <select value={datasetId} onChange={(e) => setDatasetId(e.target.value)} disabled={!datasets.length}>
              {datasets.map((ds) => (
                <option key={ds.id} value={ds.id}>
                  #{ds.id} — {ds.name} ({ds.row_count} rows, {ds.timeframe})
                </option>
              ))}
            </select>
          </label>
          <label>
            Strategy
            <select value={strategyId} onChange={(e) => setStrategyId(e.target.value)} disabled={!strategies.length}>
              {strategies.map((st) => (
                <option key={st.id} value={st.id}>
                  #{st.id} — {st.name} ({st.direction})
                </option>
              ))}
            </select>
          </label>

          <div className="form-grid cols-3">
            <label>
              Starting balance (USD)
              <input type="number" step="any" min="0.01" value={startingBalance} onChange={(e) => setStartingBalance(e.target.value)} required />
            </label>
            <label>
              Leverage (1–1000)
              <input type="number" step="any" min="1" max="1000" value={leverage} onChange={(e) => setLeverage(e.target.value)} required />
            </label>
            <label>
              Sizing (% of balance)
              <input type="number" step="any" min="0.01" max="100" value={sizingPct} onChange={(e) => setSizingPct(e.target.value)} required />
            </label>
            <label>
              Spread (pips)
              <input type="number" step="any" min="0" value={spreadPips} onChange={(e) => setSpreadPips(e.target.value)} required />
            </label>
            <label>
              Slippage (pips)
              <input type="number" step="any" min="0" value={slippagePips} onChange={(e) => setSlippagePips(e.target.value)} required />
            </label>
            <label>
              Max trades per setup
              <input type="number" step="1" min="1" value={maxTrades} onChange={(e) => setMaxTrades(e.target.value)} required />
            </label>
          </div>

          {selectedDataset && selectedStrategy && (
            <p className="muted small">
              {selectedStrategy.direction} cascade on {selectedDataset.symbol} {selectedDataset.timeframe} data ·{" "}
              {selectedDataset.name}
            </p>
          )}

          <div className="form-actions">
            <button type="submit" disabled={busy || missing}>
              {busy ? "Running…" : "Run backtest"}
            </button>
          </div>
        </form>
      </section>

      {error && <div className="alert error">{error}</div>}
    </div>
  );
}
