import { FormEvent, useState } from "react";
import { api, Meta, Strategy } from "../api";
import { errorMessage } from "../format";

interface Props {
  meta: Meta;
  strategies: Strategy[];
  onChanged: () => Promise<void>;
}

interface LayerDraft {
  timeframe: string;
  pattern: string;
}

function firstPattern(meta: Meta, direction: "bullish" | "bearish"): string {
  const match = meta.patterns.find((p) => p.direction === direction);
  return match?.name ?? "";
}

function defaultLayers(meta: Meta, direction: "bullish" | "bearish"): LayerDraft[] {
  const pattern = firstPattern(meta, direction);
  return [
    { timeframe: "H4", pattern },
    { timeframe: "M15", pattern },
  ];
}

export default function StrategiesPanel({ meta, strategies, onChanged }: Props) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [direction, setDirection] = useState<"bullish" | "bearish">("bullish");
  const [layers, setLayers] = useState<LayerDraft[]>(() => defaultLayers(meta, "bullish"));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const directional = meta.patterns.filter((p) => p.direction === direction);

  function changeDirection(value: "bullish" | "bearish") {
    setDirection(value);
    const pattern = firstPattern(meta, value);
    setLayers((current) => current.map((layer) => ({ ...layer, pattern })));
  }

  function updateLayer(index: number, patch: Partial<LayerDraft>) {
    setLayers((current) => current.map((layer, i) => (i === index ? { ...layer, ...patch } : layer)));
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const created = await api.createStrategy({
        name: name.trim(),
        description: description.trim(),
        direction,
        layers: layers.map((layer) => ({ timeframe: layer.timeframe, pattern: layer.pattern })),
      });
      setNotice(`Created strategy "${created.name}".`);
      setName("");
      setDescription("");
      setLayers(defaultLayers(meta, direction));
      await onChanged();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function remove(strategy: Strategy) {
    if (!window.confirm(`Delete strategy "${strategy.name}"?`)) {
      return;
    }
    setError(null);
    setNotice(null);
    try {
      await api.deleteStrategy(strategy.id);
      setNotice(`Deleted strategy "${strategy.name}".`);
      await onChanged();
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  function patternLabel(patternName: string): string {
    return meta.patterns.find((p) => p.name === patternName)?.label ?? patternName;
  }

  return (
    <div className="grid-2">
      <section className="card">
        <h2>Create cascade strategy</h2>
        <p className="muted">
          Layers run from highest timeframe to lowest (2 or 3 layers). Every layer must print the
          selected pattern in the same direction, and the lower-timeframe pattern must complete
          inside the monitoring window that opens when the previous layer closes.
        </p>
        <form onSubmit={submit} className="form-grid">
          <label>
            Name
            <input value={name} onChange={(e) => setName(e.target.value)} required placeholder="e.g. H4 Engulf → M15 Engulf" />
          </label>
          <label>
            Description (optional)
            <input value={description} onChange={(e) => setDescription(e.target.value)} />
          </label>
          <label>
            Direction
            <select value={direction} onChange={(e) => changeDirection(e.target.value as "bullish" | "bearish")}>
              <option value="bullish">Bullish</option>
              <option value="bearish">Bearish</option>
            </select>
          </label>

          <div className="layers">
            {layers.map((layer, index) => (
              <div className="layer-row" key={index}>
                <span className="layer-index">Layer {index + 1}</span>
                <label>
                  Timeframe
                  <select value={layer.timeframe} onChange={(e) => updateLayer(index, { timeframe: e.target.value })}>
                    {meta.timeframes.map((tf) => (
                      <option key={tf} value={tf}>
                        {tf}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Pattern
                  <select value={layer.pattern} onChange={(e) => updateLayer(index, { pattern: e.target.value })}>
                    {directional.map((p) => (
                      <option key={p.name} value={p.name}>
                        {p.label}
                      </option>
                    ))}
                  </select>
                </label>
                {layers.length > 2 && (
                  <button type="button" className="secondary" onClick={() => setLayers(layers.filter((_, i) => i !== index))}>
                    Remove
                  </button>
                )}
              </div>
            ))}
          </div>
          {layers.length < 3 && (
            <div className="form-actions">
              <button type="button" className="secondary" onClick={() => setLayers([...layers, { timeframe: "M5", pattern: firstPattern(meta, direction) }])}>
                Add layer 3
              </button>
            </div>
          )}

          <div className="form-actions">
            <button type="submit" disabled={busy}>
              {busy ? "Working…" : "Save strategy"}
            </button>
          </div>
        </form>
        <p className="muted small">
          Neutral patterns such as Doji are listed in the engine but excluded from directional
          layers. Layer timeframes must be strictly descending.
        </p>
      </section>

      {error && <div className="alert error">{error}</div>}
      {notice && <div className="alert success">{notice}</div>}

      <section className="card span-2">
        <h2>Strategies ({strategies.length})</h2>
        {strategies.length === 0 ? (
          <p className="muted">No strategies yet. Create one to run a backtest.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Name</th>
                  <th>Direction</th>
                  <th>Layers</th>
                  <th>Description</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {strategies.map((strategy) => (
                  <tr key={strategy.id}>
                    <td>{strategy.id}</td>
                    <td>{strategy.name}</td>
                    <td>
                      <span className={`tag ${strategy.direction}`}>{strategy.direction}</span>
                    </td>
                    <td>
                      {strategy.layers
                        .map((layer) => `${layer.timeframe} · ${patternLabel(layer.pattern)}`)
                        .join("  →  ")}
                    </td>
                    <td>{strategy.description || "—"}</td>
                    <td>
                      <button type="button" className="danger small" onClick={() => remove(strategy)}>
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
    </div>
  );
}
