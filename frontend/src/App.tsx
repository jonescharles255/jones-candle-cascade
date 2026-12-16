import { useCallback, useEffect, useState } from "react";
import { api, Dataset, Meta, Simulation, SimulationSummary, Strategy } from "./api";
import { errorMessage } from "./format";
import BacktestPanel from "./components/BacktestPanel";
import DatasetsPanel from "./components/DatasetsPanel";
import ResultsPanel from "./components/ResultsPanel";
import StrategiesPanel from "./components/StrategiesPanel";

type Tab = "datasets" | "strategies" | "backtest" | "results";

export default function App() {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [strategies, setStrategies] = useState<Strategy[]>([]);
  const [simulations, setSimulations] = useState<SimulationSummary[]>([]);
  const [selected, setSelected] = useState<Simulation | null>(null);
  const [tab, setTab] = useState<Tab>("datasets");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refreshDatasets = useCallback(async () => {
    setDatasets(await api.listDatasets());
  }, []);

  const refreshStrategies = useCallback(async () => {
    setStrategies(await api.listStrategies());
  }, []);

  const refreshSimulations = useCallback(async () => {
    setSimulations(await api.listSimulations());
  }, []);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const [metaData, datasetList, strategyList, simulationList] = await Promise.all([
          api.meta(),
          api.listDatasets(),
          api.listStrategies(),
          api.listSimulations(),
        ]);
        if (cancelled) return;
        setMeta(metaData);
        setDatasets(datasetList);
        setStrategies(strategyList);
        setSimulations(simulationList);
      } catch (err) {
        if (!cancelled) {
          setError(`Could not reach the backend API: ${errorMessage(err)}. Is the FastAPI server running on port 8000?`);
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  async function handleRun(simulation: Simulation) {
    setError(null);
    setSelected(simulation);
    await refreshSimulations();
    setTab("results");
  }

  async function handleSelect(id: number) {
    setError(null);
    try {
      setSelected(await api.getSimulation(id));
      setTab("results");
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  async function handleDelete(id: number) {
    if (!window.confirm(`Delete simulation #${id}?`)) {
      return;
    }
    setError(null);
    try {
      await api.deleteSimulation(id);
      if (selected?.id === id) {
        setSelected(null);
      }
      await refreshSimulations();
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  return (
    <div className="app">
      <header>
        <div>
          <h1>Jones Candle Cascade</h1>
          <p className="tagline">
            Deterministic multi-timeframe candlestick strategy lab and virtual trading simulator
          </p>
        </div>
        <div className="disclaimer">
          Educational simulator · Synthetic or user-imported data only · Virtual funds only · No live
          trading · Not financial advice
        </div>
      </header>

      <nav className="tabs">
        {(
          [
            ["datasets", `Datasets (${datasets.length})`],
            ["strategies", `Strategies (${strategies.length})`],
            ["backtest", "Backtest"],
            ["results", `Results (${simulations.length})`],
          ] as [Tab, string][]
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            className={tab === key ? "tab active" : "tab"}
            onClick={() => setTab(key)}
          >
            {label}
          </button>
        ))}
      </nav>

      {error && <div className="alert error">{error}</div>}

      {loading || meta === null ? (
        <p className="muted">Loading…</p>
      ) : (
        <main>
          {tab === "datasets" && <DatasetsPanel datasets={datasets} onChanged={refreshDatasets} />}
          {tab === "strategies" && (
            <StrategiesPanel meta={meta} strategies={strategies} onChanged={refreshStrategies} />
          )}
          {tab === "backtest" && (
            <BacktestPanel datasets={datasets} strategies={strategies} onRun={handleRun} />
          )}
          {tab === "results" && (
            <ResultsPanel
              simulations={simulations}
              selected={selected}
              onSelect={handleSelect}
              onDelete={handleDelete}
            />
          )}
        </main>
      )}

      <footer>
        Jones Candle Cascade is an educational market-replay and strategy-research simulator. Prices are
        synthetic unless you import your own CSV, all money is virtual, and nothing here is financial
        advice.
      </footer>
    </div>
  );
}
