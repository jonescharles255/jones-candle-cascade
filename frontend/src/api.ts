export interface PatternInfo {
  name: string;
  label: string;
  direction: "bullish" | "bearish" | "neutral";
  candles: number;
  description: string;
}

export interface SymbolSpec {
  symbol: string;
  pip_size: number;
  account_currency: string;
  quote_currency: string;
  base_currency: string;
}

export interface Meta {
  timeframes: string[];
  patterns: PatternInfo[];
  symbols: SymbolSpec[];
}

export interface Gap {
  from_ts: number;
  to_ts: number;
  missing_intervals: number;
  seconds: number;
}

export interface Dataset {
  id: number;
  name: string;
  symbol: string;
  timeframe: string;
  source: string;
  row_count: number;
  start_ts: number;
  end_ts: number;
  gap_count: number;
  gaps: Gap[];
  sha256: string;
  created_at: string;
}

export interface StrategyLayer {
  layer_index: number;
  timeframe: string;
  pattern: string;
}

export interface Strategy {
  id: number;
  name: string;
  description: string;
  direction: "bullish" | "bearish";
  layer_count: number;
  layers: StrategyLayer[];
  created_at: string;
  updated_at: string;
}

export interface StrategyPayload {
  name: string;
  description: string;
  direction: "bullish" | "bearish";
  layers: { timeframe: string; pattern: string }[];
}

export interface Trade {
  setup_id: string;
  direction: string;
  entry_ts: number;
  entry_price: number;
  exit_ts: number;
  exit_price: number;
  stop_loss: number;
  units: number;
  notional: number;
  pnl: number;
  exit_reason: string;
  pattern: string;
  timeframe: string;
}

export interface StrategyEvent {
  ts: number;
  type: string;
  setup_id: string | null;
  message: string;
}

export interface Metrics {
  total_trades?: number;
  winning_trades?: number;
  losing_trades?: number;
  breakeven_trades?: number;
  win_rate_pct?: number;
  net_profit?: number;
  gross_profit?: number;
  gross_loss?: number;
  profit_factor?: number | null;
  final_balance?: number;
  return_pct?: number;
  max_drawdown_abs?: number;
  max_drawdown_pct?: number;
  avg_winning_trade?: number;
  avg_losing_trade?: number;
  avg_r_multiple?: number;
  avg_trade_duration_seconds?: number;
}

export interface Simulation {
  id: number;
  dataset_id: number;
  dataset_name: string;
  strategy_id: number;
  strategy_name: string;
  mode: string;
  status: string;
  config: Record<string, unknown>;
  metrics: Metrics;
  created_at: string;
  trades: Trade[];
  events: StrategyEvent[];
}

export interface SimulationSummary {
  id: number;
  dataset_id: number;
  dataset_name: string;
  strategy_id: number;
  strategy_name: string;
  mode: string;
  status: string;
  starting_balance: number;
  leverage: number;
  sizing_pct: number;
  metrics: Metrics;
  created_at: string;
}

export interface SimulationPayload {
  dataset_id: number;
  strategy_id: number;
  starting_balance: number;
  leverage: number;
  sizing_pct: number;
  spread_pips: number;
  slippage_pips: number;
  max_trades_per_setup: number;
}

export class ApiError extends Error {
  errors?: string[];

  constructor(message: string, errors?: string[]) {
    super(message);
    this.name = "ApiError";
    this.errors = errors;
  }
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const init: RequestInit = { ...options };
  if (options?.body && !(options.body instanceof FormData)) {
    init.headers = { "Content-Type": "application/json", ...(options.headers ?? {}) };
  }
  const response = await fetch(`/api${path}`, init);
  if (!response.ok) {
    let detail: unknown = null;
    try {
      const payload = await response.json();
      detail = payload?.detail;
    } catch {
      detail = null;
    }
    if (typeof detail === "string") {
      throw new ApiError(detail);
    }
    if (detail && typeof detail === "object" && "errors" in detail) {
      const d = detail as { message?: string; errors?: string[] };
      throw new ApiError(d.message ?? "Validation failed", d.errors ?? []);
    }
    if (Array.isArray(detail)) {
      const message = detail
        .map((item: { loc?: (string | number)[]; msg?: string }) => `${(item.loc ?? []).slice(1).join(".")}: ${item.msg ?? "invalid"}`)
        .join("; ");
      throw new ApiError(message || `Request failed (${response.status})`);
    }
    throw new ApiError(`Request failed (${response.status})`);
  }
  return response.json() as Promise<T>;
}

export const api = {
  meta: () => request<Meta>("/meta"),
  listDatasets: () => request<Dataset[]>("/datasets"),
  createSynthetic: (payload: { name?: string; seed: number; days: number }) =>
    request<Dataset>("/datasets/synthetic", { method: "POST", body: JSON.stringify(payload) }),
  importCsvText: (payload: { name: string; timeframe: string; csv_text: string }) =>
    request<Dataset>("/datasets/import", { method: "POST", body: JSON.stringify(payload) }),
  importCsvFile: (file: File, name: string, timeframe: string) => {
    const form = new FormData();
    form.append("file", file);
    form.append("name", name);
    form.append("timeframe", timeframe);
    return request<Dataset>("/datasets/import-file", { method: "POST", body: form });
  },
  listStrategies: () => request<Strategy[]>("/strategies"),
  createStrategy: (payload: StrategyPayload) =>
    request<Strategy>("/strategies", { method: "POST", body: JSON.stringify(payload) }),
  deleteStrategy: (id: number) => request<{ deleted: boolean }>(`/strategies/${id}`, { method: "DELETE" }),
  listSimulations: () => request<SimulationSummary[]>("/simulations"),
  getSimulation: (id: number) => request<Simulation>(`/simulations/${id}`),
  createSimulation: (payload: SimulationPayload) =>
    request<Simulation>("/simulations", { method: "POST", body: JSON.stringify(payload) }),
  deleteSimulation: (id: number) => request<{ deleted: boolean }>(`/simulations/${id}`, { method: "DELETE" }),
};
