import { FormEvent, useState } from "react";
import { api, ApiError, Dataset } from "../api";
import { errorMessage, formatUtc } from "../format";

interface Props {
  datasets: Dataset[];
  onChanged: () => Promise<void>;
}

export default function DatasetsPanel({ datasets, onChanged }: Props) {
  const [seed, setSeed] = useState("42");
  const [days, setDays] = useState("14");
  const [synthName, setSynthName] = useState("");
  const [csvName, setCsvName] = useState("");
  const [csvTimeframe, setCsvTimeframe] = useState("M15");
  const [csvText, setCsvText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [fileInputKey, setFileInputKey] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [errorList, setErrorList] = useState<string[]>([]);
  const [notice, setNotice] = useState<string | null>(null);

  function fail(err: unknown) {
    setNotice(null);
    setError(errorMessage(err));
    setErrorList(err instanceof ApiError ? err.errors ?? [] : []);
  }

  async function generate(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setErrorList([]);
    setNotice(null);
    try {
      const ds = await api.createSynthetic({
        name: synthName.trim() || undefined,
        seed: Number(seed),
        days: Number(days),
      });
      setNotice(`Created "${ds.name}" with ${ds.row_count} M15 candles.`);
      setSynthName("");
      await onChanged();
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  async function importCsv(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setErrorList([]);
    setNotice(null);
    try {
      const name = csvName.trim();
      const ds = file
        ? await api.importCsvFile(file, name, csvTimeframe)
        : await api.importCsvText({ name, timeframe: csvTimeframe, csv_text: csvText });
      setNotice(`Imported "${ds.name}" (${ds.row_count} rows, ${ds.gap_count} gap(s)).`);
      setCsvName("");
      setCsvText("");
      setFile(null);
      setFileInputKey((k) => k + 1);
      await onChanged();
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid-2">
      <section className="card">
        <h2>Generate synthetic EUR/USD</h2>
        <p className="muted">
          Deterministic business-day M15 candles generated locally. Same seed and day count always
          produce identical data. Weekends are skipped.
        </p>
        <form onSubmit={generate} className="form-grid">
          <label>
            Name (optional)
            <input value={synthName} onChange={(e) => setSynthName(e.target.value)} placeholder="e.g. EURUSD 14d seed 42" />
          </label>
          <label>
            Seed
            <input type="number" value={seed} onChange={(e) => setSeed(e.target.value)} required />
          </label>
          <label>
            Days (business days)
            <input type="number" min={1} max={365} value={days} onChange={(e) => setDays(e.target.value)} required />
          </label>
          <div className="form-actions">
            <button type="submit" disabled={busy}>
              {busy ? "Working…" : "Generate dataset"}
            </button>
          </div>
        </form>
      </section>

      <section className="card">
        <h2>Import OHLC CSV</h2>
        <p className="muted">
          Required columns: timestamp, open, high, low, close (optional: volume). Timestamps are
          interpreted as UTC. Invalid rows are reported with row numbers.
        </p>
        <form onSubmit={importCsv} className="form-grid">
          <label>
            Dataset name
            <input value={csvName} onChange={(e) => setCsvName(e.target.value)} required placeholder="e.g. My EURUSD M15 CSV" />
          </label>
          <label>
            Timeframe
            <select value={csvTimeframe} onChange={(e) => setCsvTimeframe(e.target.value)}>
              {["M5", "M15", "M30", "H1", "H4", "D1"].map((tf) => (
                <option key={tf} value={tf}>
                  {tf}
                </option>
              ))}
            </select>
          </label>
          <label>
            CSV file (optional)
            <input
              key={fileInputKey}
              type="file"
              accept=".csv,text/csv"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            />
          </label>
          <label>
            …or paste CSV text
            <textarea
              rows={5}
              value={csvText}
              onChange={(e) => setCsvText(e.target.value)}
              placeholder={"timestamp,open,high,low,close\n2026-01-05T00:00:00Z,1.10,1.11,1.09,1.105"}
            />
          </label>
          <div className="form-actions">
            <button type="submit" disabled={busy || (!file && !csvText.trim())}>
              {busy ? "Working…" : "Import CSV"}
            </button>
          </div>
        </form>
      </section>

      {error && (
        <div className="alert error">
          <strong>{error}</strong>
          {errorList.length > 0 && (
            <ul>
              {errorList.map((item, idx) => (
                <li key={idx}>{item}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      {notice && <div className="alert success">{notice}</div>}

      <section className="card span-2">
        <h2>Datasets ({datasets.length})</h2>
        {datasets.length === 0 ? (
          <p className="muted">No datasets yet. Generate synthetic data or import a CSV to begin.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Name</th>
                  <th>Symbol</th>
                  <th>TF</th>
                  <th>Source</th>
                  <th className="num">Rows</th>
                  <th>Range (UTC)</th>
                  <th className="num">Gaps</th>
                  <th>SHA-256</th>
                </tr>
              </thead>
              <tbody>
                {datasets.map((ds) => (
                  <tr key={ds.id}>
                    <td>{ds.id}</td>
                    <td>{ds.name}</td>
                    <td>{ds.symbol}</td>
                    <td>{ds.timeframe}</td>
                    <td>{ds.source}</td>
                    <td className="num">{ds.row_count}</td>
                    <td>
                      {formatUtc(ds.start_ts)} → {formatUtc(ds.end_ts)}
                    </td>
                    <td className="num">{ds.gap_count}</td>
                    <td className="mono" title={ds.sha256}>
                      {ds.sha256.slice(0, 12)}…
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
