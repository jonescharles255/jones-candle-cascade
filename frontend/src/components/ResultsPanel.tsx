import { Simulation, SimulationSummary } from "../api";
import { formatMoney, formatNumber, formatPercent, formatUtc } from "../format";

interface Props {
  simulations: SimulationSummary[];
  selected: Simulation | null;
  onSelect: (id: number) => void;
  onDelete: (id: number) => void;
}

function metric(value: number | undefined | null, formatter: (v: number) => string): string {
  if (value === undefined || value === null || Number.isNaN(value)) {
    return "—";
  }
  return formatter(value);
}

export default function ResultsPanel({ simulations, selected, onSelect, onDelete }: Props) {
  return (
    <div className="grid-2">
      <section className="card">
        <h2>Saved simulations ({simulations.length})</h2>
        {simulations.length === 0 ? (
          <p className="muted">No simulations yet. Run a backtest to see results here.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Dataset</th>
                  <th>Strategy</th>
                  <th>Status</th>
                  <th className="num">Trades</th>
                  <th className="num">Net P/L</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {simulations.map((sim) => (
                  <tr key={sim.id} className={selected?.id === sim.id ? "selected" : undefined}>
                    <td>{sim.id}</td>
                    <td>{sim.dataset_name}</td>
                    <td>{sim.strategy_name}</td>
                    <td>{sim.status}</td>
                    <td className="num">{sim.metrics.total_trades ?? "—"}</td>
                    <td className={`num ${(sim.metrics.net_profit ?? 0) < 0 ? "neg" : "pos"}`}>
                      {metric(sim.metrics.net_profit, (v) => formatMoney(v))}
                    </td>
                    <td className="actions">
                      <button type="button" className="secondary small" onClick={() => onSelect(sim.id)}>
                        View
                      </button>
                      <button type="button" className="danger small" onClick={() => onDelete(sim.id)}>
                        Delete
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {selected === null ? (
        <section className="card">
          <h2>Result details</h2>
          <p className="muted">Select a saved simulation or run a new backtest.</p>
        </section>
      ) : (
        <section className="card">
          <h2>
            Simulation #{selected.id} — {selected.strategy_name}
          </h2>
          <p className="muted small">
            Dataset: {selected.dataset_name} · Mode: {selected.mode} · Status: {selected.status} · Created:{" "}
            {selected.created_at}
          </p>

          <div className="metrics">
            <div className="metric">
              <span>Total trades</span>
              <strong>{selected.metrics.total_trades ?? 0}</strong>
            </div>
            <div className="metric">
              <span>Win rate</span>
              <strong>{formatPercent(selected.metrics.win_rate_pct)}</strong>
            </div>
            <div className="metric">
              <span>Net profit</span>
              <strong className={(selected.metrics.net_profit ?? 0) < 0 ? "neg" : "pos"}>
                {formatMoney(selected.metrics.net_profit)}
              </strong>
            </div>
            <div className="metric">
              <span>Final balance</span>
              <strong>{formatMoney(selected.metrics.final_balance)}</strong>
            </div>
            <div className="metric">
              <span>Return</span>
              <strong>{formatPercent(selected.metrics.return_pct)}</strong>
            </div>
            <div className="metric">
              <span>Profit factor</span>
              <strong>
                {selected.metrics.profit_factor === null
                  ? "∞"
                  : metric(selected.metrics.profit_factor, (v) => formatNumber(v, 2))}
              </strong>
            </div>
            <div className="metric">
              <span>Max drawdown</span>
              <strong>
                {formatMoney(selected.metrics.max_drawdown_abs)} ({formatPercent(selected.metrics.max_drawdown_pct)})
              </strong>
            </div>
            <div className="metric">
              <span>Avg R multiple</span>
              <strong>{metric(selected.metrics.avg_r_multiple, (v) => formatNumber(v, 2))}</strong>
            </div>
          </div>

          <h3>Trades ({selected.trades.length})</h3>
          {selected.trades.length === 0 ? (
            <p className="muted">No trades were triggered by this strategy on this dataset.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Entry (UTC)</th>
                    <th>Dir</th>
                    <th className="num">Entry</th>
                    <th className="num">Stop</th>
                    <th>Exit (UTC)</th>
                    <th className="num">Exit</th>
                    <th>Reason</th>
                    <th className="num">Notional</th>
                    <th className="num">P/L</th>
                  </tr>
                </thead>
                <tbody>
                  {selected.trades.map((trade, idx) => (
                    <tr key={`${trade.setup_id}-${idx}`}>
                      <td>{formatUtc(trade.entry_ts)}</td>
                      <td>{trade.direction}</td>
                      <td className="num">{formatNumber(trade.entry_price, 5)}</td>
                      <td className="num">{formatNumber(trade.stop_loss, 5)}</td>
                      <td>{formatUtc(trade.exit_ts)}</td>
                      <td className="num">{formatNumber(trade.exit_price, 5)}</td>
                      <td>{trade.exit_reason}</td>
                      <td className="num">{formatMoney(trade.notional)}</td>
                      <td className={`num ${trade.pnl < 0 ? "neg" : "pos"}`}>{formatMoney(trade.pnl)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <h3>Events ({selected.events.length})</h3>
          {selected.events.length === 0 ? (
            <p className="muted">No cascade events were emitted.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Time (UTC)</th>
                    <th>Type</th>
                    <th>Setup</th>
                    <th>Message</th>
                  </tr>
                </thead>
                <tbody>
                  {selected.events.map((event, idx) => (
                    <tr key={idx}>
                      <td>{formatUtc(event.ts)}</td>
                      <td>{event.type}</td>
                      <td className="mono">{event.setup_id ?? "—"}</td>
                      <td>{event.message}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
