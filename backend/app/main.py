"""FastAPI application for Jones Candle Cascade."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from . import repository, simulation_store
from .config import SYMBOL_SPECS, TIMEFRAMES, TIMEFRAME_ORDER
from .db import default_db_path, init_db
from .domain.aggregation import aggregate_candles
from .domain.datasets import DatasetValidationError, generate_synthetic_eurusd, parse_csv
from .domain.execution import SimulationConfig, run_backtest
from .domain.patterns import PATTERNS
from .domain.strategy import Layer, StrategyDefinition


def get_db_path() -> Path:
    return Path(os.environ.get("JCC_DB_PATH") or default_db_path())


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db(get_db_path())
    yield


app = FastAPI(title="Jones Candle Cascade", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --------------------------------------------------------------------------
# Request models
# --------------------------------------------------------------------------


class SyntheticRequest(BaseModel):
    name: str | None = None
    seed: int = 42
    days: int = Field(14, ge=1, le=365)
    start: str = "2026-01-05T00:00:00Z"
    start_price: float = Field(1.10, gt=0)


class CsvImportRequest(BaseModel):
    name: str
    timeframe: str = "M15"
    csv_text: str


class LayerIn(BaseModel):
    timeframe: str
    pattern: str


class StrategyIn(BaseModel):
    name: str
    description: str = ""
    direction: str
    layers: list[LayerIn]


class SimulationIn(BaseModel):
    dataset_id: int
    strategy_id: int
    starting_balance: float = Field(10000.0, gt=0)
    leverage: float = Field(100.0, ge=1, le=1000)
    sizing_pct: float = Field(1.0, gt=0, le=100)
    spread_pips: float = Field(1.0, ge=0)
    slippage_pips: float = Field(0.2, ge=0)
    max_trades_per_setup: int = Field(1, ge=1)
    mode: str = "backtest"


# --------------------------------------------------------------------------
# Meta / health
# --------------------------------------------------------------------------


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/meta")
def meta() -> dict:
    return {
        "timeframes": TIMEFRAME_ORDER,
        "patterns": [asdict(pattern) for pattern in PATTERNS.values()],
        "symbols": [{"symbol": symbol, **spec} for symbol, spec in SYMBOL_SPECS.items()],
    }


# --------------------------------------------------------------------------
# Datasets
# --------------------------------------------------------------------------


def _candle_dict(candle) -> dict:
    return {
        "ts": candle.ts,
        "open": candle.open,
        "high": candle.high,
        "low": candle.low,
        "close": candle.close,
        "volume": candle.volume,
    }


def _import_csv_text(name: str, timeframe: str, csv_text: str) -> dict:
    try:
        candles, _report = parse_csv(csv_text, timeframe)
    except DatasetValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail={"message": "CSV validation failed", "errors": exc.errors},
        ) from exc
    try:
        return repository.create_dataset(
            get_db_path(),
            name=name,
            symbol="EURUSD",
            timeframe=timeframe,
            source="csv_import",
            candles=candles,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/datasets")
def datasets_list() -> list[dict]:
    return repository.list_datasets(get_db_path())


@app.post("/api/datasets/synthetic", status_code=201)
def create_synthetic(req: SyntheticRequest) -> dict:
    try:
        candles = generate_synthetic_eurusd(
            seed=req.seed,
            days=req.days,
            start=req.start,
            start_price=req.start_price,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    name = (req.name or "").strip() or f"Synthetic EURUSD M15 (seed {req.seed}, {req.days}d)"
    try:
        return repository.create_dataset(
            get_db_path(),
            name=name,
            symbol="EURUSD",
            timeframe="M15",
            source="synthetic",
            candles=candles,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/datasets/import", status_code=201)
def import_csv_json(req: CsvImportRequest) -> dict:
    return _import_csv_text(req.name, req.timeframe, req.csv_text)


@app.post("/api/datasets/import-file", status_code=201)
async def import_csv_file(
    file: UploadFile = File(...),
    name: str = Form(...),
    timeframe: str = Form("M15"),
) -> dict:
    raw = await file.read()
    try:
        csv_text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=422, detail="CSV file must be UTF-8 encoded text") from exc
    return _import_csv_text(name, timeframe, csv_text)


@app.get("/api/datasets/{dataset_id}")
def dataset_detail(dataset_id: int) -> dict:
    dataset = repository.get_dataset(get_db_path(), dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")
    return dataset


@app.get("/api/datasets/{dataset_id}/candles")
def dataset_candles(
    dataset_id: int,
    timeframe: str = Query("M15"),
    limit: int = Query(500, ge=1, le=20000),
    offset: int = Query(0, ge=0),
) -> dict:
    db = get_db_path()
    dataset = repository.get_dataset(db, dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")
    if timeframe not in TIMEFRAMES:
        raise HTTPException(status_code=400, detail=f"Unknown timeframe: {timeframe}")
    candles = repository.get_dataset_candles(db, dataset_id) or []
    try:
        series = (
            candles
            if timeframe == dataset["timeframe"]
            else aggregate_candles(candles, dataset["timeframe"], timeframe)
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    total = len(series)
    page = series[offset:offset + limit]
    return {
        "dataset_id": dataset_id,
        "base_timeframe": dataset["timeframe"],
        "timeframe": timeframe,
        "total": total,
        "offset": offset,
        "limit": limit,
        "candles": [_candle_dict(candle) for candle in page],
    }


# --------------------------------------------------------------------------
# Strategies
# --------------------------------------------------------------------------


def _layers_payload(layers: list[LayerIn]) -> list[dict]:
    return [{"timeframe": layer.timeframe, "pattern": layer.pattern} for layer in layers]


@app.get("/api/strategies")
def strategies_list() -> list[dict]:
    return repository.list_strategies(get_db_path())


@app.post("/api/strategies", status_code=201)
def create_strategy(req: StrategyIn) -> dict:
    try:
        return repository.create_strategy(
            get_db_path(),
            name=req.name,
            description=req.description,
            direction=req.direction,
            layers=_layers_payload(req.layers),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/strategies/{strategy_id}")
def strategy_detail(strategy_id: int) -> dict:
    strategy = repository.get_strategy(get_db_path(), strategy_id)
    if not strategy:
        raise HTTPException(status_code=404, detail="Strategy not found")
    return strategy


@app.put("/api/strategies/{strategy_id}")
def update_strategy(strategy_id: int, req: StrategyIn) -> dict:
    try:
        return repository.update_strategy(
            get_db_path(),
            strategy_id,
            name=req.name,
            description=req.description,
            direction=req.direction,
            layers=_layers_payload(req.layers),
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/strategies/{strategy_id}")
def delete_strategy(strategy_id: int) -> dict:
    try:
        repository.delete_strategy(get_db_path(), strategy_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"deleted": True, "id": strategy_id}


# --------------------------------------------------------------------------
# Simulations
# --------------------------------------------------------------------------


@app.post("/api/simulations", status_code=201)
def create_simulation_run(req: SimulationIn) -> dict:
    db = get_db_path()
    dataset = repository.get_dataset(db, req.dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")
    stored_strategy = repository.get_strategy(db, req.strategy_id)
    if not stored_strategy:
        raise HTTPException(status_code=404, detail="Strategy not found")
    if dataset["symbol"] not in SYMBOL_SPECS:
        raise HTTPException(status_code=400, detail=f"Unsupported symbol: {dataset['symbol']}")
    try:
        config = SimulationConfig(
            starting_balance=req.starting_balance,
            leverage=req.leverage,
            sizing_pct=req.sizing_pct,
            spread_pips=req.spread_pips,
            slippage_pips=req.slippage_pips,
            max_trades_per_setup=req.max_trades_per_setup,
            mode=req.mode,
            symbol=dataset["symbol"],
        )
        config.validate()
        strategy = StrategyDefinition(
            direction=stored_strategy["direction"],
            layers=tuple(
                Layer(layer["timeframe"], layer["pattern"])
                for layer in stored_strategy["layers"]
            ),
        )
        candles = repository.get_dataset_candles(db, req.dataset_id) or []
        simulation_id = simulation_store.create_simulation(
            db,
            dataset_id=req.dataset_id,
            strategy_id=req.strategy_id,
            config=config,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        result = run_backtest(
            candles,
            dataset["timeframe"],
            strategy,
            config,
            strategy_id=req.strategy_id,
            simulation_id=simulation_id,
        )
        simulation_store.complete_simulation(db, simulation_id, result)
    except Exception as exc:  # noqa: BLE001 - clean up the running row on engine failure
        simulation_store.delete_simulation(db, simulation_id)
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    simulation = simulation_store.get_simulation(db, simulation_id)
    if simulation is None:
        raise HTTPException(status_code=500, detail="Simulation was not saved")
    return simulation


@app.get("/api/simulations")
def simulations_list() -> list[dict]:
    return simulation_store.list_simulations(get_db_path())


@app.get("/api/simulations/{simulation_id}")
def simulation_detail(simulation_id: int) -> dict:
    simulation = simulation_store.get_simulation(get_db_path(), simulation_id)
    if not simulation:
        raise HTTPException(status_code=404, detail="Simulation not found")
    return simulation


@app.delete("/api/simulations/{simulation_id}")
def delete_simulation(simulation_id: int) -> dict:
    try:
        simulation_store.delete_simulation(get_db_path(), simulation_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"deleted": True, "id": simulation_id}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=True)
