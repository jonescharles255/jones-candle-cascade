"""API tests via FastAPI TestClient."""
from __future__ import annotations

import os

import pytest

from app import repository
from app.domain.datasets import generate_synthetic_eurusd

LAYERS = [
    {"timeframe": "H4", "pattern": "bullish_engulfing"},
    {"timeframe": "M15", "pattern": "bullish_engulfing"},
]

GOOD_CSV = (
    "timestamp,open,high,low,close\n"
    "2026-01-05T00:00:00Z,1.10,1.11,1.09,1.105\n"
    "2026-01-05T00:15:00Z,1.105,1.12,1.10,1.115\n"
)


def _synthetic(client, days=5, seed=42, name="Synth"):
    r = client.post("/api/datasets/synthetic", json={"days": days, "seed": seed, "name": name})
    assert r.status_code == 201, r.text
    return r.json()


def _strategy(client, name="Smoke", **overrides):
    payload = {"name": name, "direction": "bullish", "layers": LAYERS}
    payload.update(overrides)
    return client.post("/api/strategies", json=payload)


def test_health_and_meta(client) -> None:
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}
    meta = client.get("/api/meta").json()
    assert meta["timeframes"] == ["M5", "M15", "M30", "H1", "H4", "D1"]
    assert len(meta["patterns"]) == 7
    assert {"name", "label", "direction", "candles", "description"} <= set(meta["patterns"][0])
    assert meta["symbols"][0]["symbol"] == "EURUSD"
    assert meta["symbols"][0]["pip_size"] == 0.0001


def test_synthetic_dataset_listing_and_candles(client) -> None:
    ds = _synthetic(client, days=3, name="ThreeDays")
    assert ds["id"] > 0
    assert ds["name"] == "ThreeDays"
    assert ds["symbol"] == "EURUSD"
    assert ds["timeframe"] == "M15"
    assert ds["row_count"] == 288
    assert ds["gap_count"] == 0
    assert len(ds["sha256"]) == 64

    listing = client.get("/api/datasets").json()
    assert [d["id"] for d in listing] == [ds["id"]]
    assert client.get(f"/api/datasets/{ds['id']}").json() == ds
    assert client.get("/api/datasets/9999").status_code == 404

    m15 = client.get(f"/api/datasets/{ds['id']}/candles", params={"timeframe": "M15", "limit": 16}).json()
    assert m15["total"] == 288 and len(m15["candles"]) == 16
    assert m15["candles"][0]["ts"] == ds["start_ts"]
    assert m15["candles"][0]["open"] == 1.10

    page = client.get(
        f"/api/datasets/{ds['id']}/candles", params={"timeframe": "M15", "limit": 5, "offset": 10}
    ).json()
    assert len(page["candles"]) == 5
    assert page["candles"][0]["ts"] == ds["start_ts"] + 10 * 900

    h4 = client.get(f"/api/datasets/{ds['id']}/candles", params={"timeframe": "H4"}).json()
    assert h4["total"] == 18 and len(h4["candles"]) == 18
    first = h4["candles"][0]
    chunk = m15["candles"]
    assert first["ts"] == ds["start_ts"]
    assert first["open"] == chunk[0]["open"]
    assert first["close"] == chunk[-1]["close"]
    assert first["high"] == max(c["high"] for c in chunk)
    assert first["low"] == min(c["low"] for c in chunk)

    d1 = client.get(f"/api/datasets/{ds['id']}/candles", params={"timeframe": "D1"}).json()
    assert d1["total"] == 3 and len(d1["candles"]) == 3

    assert client.get(f"/api/datasets/{ds['id']}/candles", params={"timeframe": "H2"}).status_code == 400
    assert client.get(f"/api/datasets/{ds['id']}/candles", params={"limit": 0}).status_code == 422
    assert client.get("/api/datasets/9999/candles").status_code == 404


def test_synthetic_request_validation(client) -> None:
    assert client.post("/api/datasets/synthetic", json={"days": 0}).status_code == 422
    assert client.post("/api/datasets/synthetic", json={"days": 400}).status_code == 422
    assert client.post("/api/datasets/synthetic", json={"start_price": -1}).status_code == 422
    r = client.post("/api/datasets/synthetic", json={"start": "not-a-date"})
    assert r.status_code == 400
    assert client.get("/api/datasets").json() == []


def test_csv_import_json_errors_and_gaps(client) -> None:
    r = client.post("/api/datasets/import", json={"name": "Good", "csv_text": GOOD_CSV})
    assert r.status_code == 201, r.text
    ds = r.json()
    assert ds["row_count"] == 2 and ds["gap_count"] == 0 and ds["source"] == "csv_import"

    gapped = (
        "timestamp,open,high,low,close\n"
        "2026-01-05T00:00:00Z,1.10,1.11,1.09,1.105\n"
        "2026-01-05T00:45:00Z,1.105,1.12,1.10,1.115\n"
    )
    r = client.post("/api/datasets/import", json={"name": "Gap", "csv_text": gapped})
    assert r.status_code == 201
    assert r.json()["gap_count"] == 1

    bad_ohlc = (
        "timestamp,open,high,low,close\n"
        "2026-01-05T00:00:00Z,1.10,1.00,1.20,1.10\n"
    )
    r = client.post("/api/datasets/import", json={"name": "Bad", "csv_text": bad_ohlc})
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert detail["message"] == "CSV validation failed"
    assert any("invalid OHLC" in e for e in detail["errors"])

    r = client.post("/api/datasets/import", json={"name": "NoCol", "csv_text": "timestamp,open\n1,2\n"})
    assert r.status_code == 422 and any("Missing required column" in e for e in r.json()["detail"]["errors"])

    r = client.post("/api/datasets/import", json={"name": "BadTF", "timeframe": "H2", "csv_text": GOOD_CSV})
    assert r.status_code == 422 and any("Unknown timeframe" in e for e in r.json()["detail"]["errors"])


def test_csv_import_file_upload(client) -> None:
    files = {"file": ("data.csv", GOOD_CSV.encode("utf-8"), "text/csv")}
    r = client.post("/api/datasets/import-file", data={"name": "Upload", "timeframe": "M15"}, files=files)
    assert r.status_code == 201, r.text
    assert r.json()["row_count"] == 2 and r.json()["source"] == "csv_import"

    files = {"file": ("bad.csv", b"\xff\xfe\x00bad", "text/csv")}
    r = client.post("/api/datasets/import-file", data={"name": "Bad", "timeframe": "M15"}, files=files)
    assert r.status_code == 422 and "UTF-8" in r.json()["detail"]


def test_strategy_crud_and_validation(client) -> None:
    r = _strategy(client)
    assert r.status_code == 201, r.text
    st = r.json()
    assert st["layer_count"] == 2
    assert [l["timeframe"] for l in st["layers"]] == ["H4", "M15"]
    assert st["layers"][0]["layer_index"] == 0

    assert [s["id"] for s in client.get("/api/strategies").json()] == [st["id"]]
    assert client.get(f"/api/strategies/{st['id']}").json() == st

    bearish_layers = [
        {"timeframe": "H4", "pattern": "bearish_engulfing"},
        {"timeframe": "M15", "pattern": "bearish_engulfing"},
    ]
    r = client.put(
        f"/api/strategies/{st['id']}",
        json={"name": "Renamed", "description": "d", "direction": "bearish", "layers": bearish_layers},
    )
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Renamed" and r.json()["direction"] == "bearish"

    r = client.put(
        "/api/strategies/9999",
        json={"name": "X", "direction": "bullish", "layers": LAYERS},
    )
    assert r.status_code == 404

    bad_payloads = [
        {"name": "One", "direction": "bullish", "layers": LAYERS[:1]},
        {"name": "Order", "direction": "bullish", "layers": [LAYERS[1], LAYERS[0]]},
        {"name": "Doji", "direction": "bullish", "layers": [{"timeframe": "H4", "pattern": "doji"}, LAYERS[1]]},
        {"name": "Dir", "direction": "bullish", "layers": [{"timeframe": "H4", "pattern": "shooting_star"}, LAYERS[1]]},
        {"name": "Pat", "direction": "bullish", "layers": [{"timeframe": "H4", "pattern": "nope"}, LAYERS[1]]},
        {"name": "TF", "direction": "bullish", "layers": [{"timeframe": "H2", "pattern": "hammer"}, LAYERS[1]]},
    ]
    for payload in bad_payloads:
        r = client.post("/api/strategies", json=payload)
        assert r.status_code == 400, (payload["name"], r.status_code, r.text)

    r = client.delete(f"/api/strategies/{st['id']}")
    assert r.status_code == 200 and r.json() == {"deleted": True, "id": st["id"]}
    assert client.delete(f"/api/strategies/{st['id']}").status_code == 404
    assert client.get(f"/api/strategies/{st['id']}").status_code == 404


def test_simulation_flow_golden(client) -> None:
    ds = _synthetic(client, days=5, name="Synth5")
    st = _strategy(client, name="Golden").json()
    payload = {
        "dataset_id": ds["id"],
        "strategy_id": st["id"],
        "starting_balance": 10000,
        "leverage": 100,
        "sizing_pct": 1.0,
        "spread_pips": 1.0,
        "slippage_pips": 0.2,
        "max_trades_per_setup": 1,
    }
    r = client.post("/api/simulations", json=payload)
    assert r.status_code == 201, r.text
    sim = r.json()
    assert sim["status"] == "completed"
    assert sim["mode"] == "backtest"
    assert sim["dataset_name"] == "Synth5"
    assert sim["strategy_name"] == "Golden"
    assert sim["config"]["leverage"] == 100.0
    assert sim["config"]["spread_pips"] == 1.0
    assert len(sim["trades"]) == 2
    assert len(sim["events"]) == 8
    assert sim["metrics"]["total_trades"] == 2
    assert sim["metrics"]["final_balance"] == pytest.approx(9984.159900240396, abs=1e-6)
    assert sim["metrics"]["net_profit"] == pytest.approx(-15.840099759604, abs=1e-6)
    for trade in sim["trades"]:
        assert set(trade) == {
            "setup_id", "direction", "entry_ts", "entry_price", "exit_ts", "exit_price",
            "stop_loss", "units", "notional", "pnl", "exit_reason", "pattern", "timeframe",
        }
        assert trade["direction"] == "bullish"
        assert trade["pattern"] == "bullish_engulfing"
        assert trade["timeframe"] == "M15"
        assert trade["exit_reason"] in {"stop_loss", "gap_stop", "end_of_data"}
    entries = [t["entry_ts"] for t in sim["trades"]]
    assert entries == sorted(entries)
    assert sim["events"][0]["type"] == "setup_opened"

    listing = client.get("/api/simulations").json()
    assert len(listing) == 1
    assert listing[0]["id"] == sim["id"]
    assert listing[0]["status"] == "completed"
    assert listing[0]["metrics"]["total_trades"] == 2
    assert "trades" not in listing[0]
    assert client.get(f"/api/simulations/{sim['id']}").json() == sim
    assert client.get("/api/simulations/9999").status_code == 404

    r = client.delete(f"/api/simulations/{sim['id']}")
    assert r.status_code == 200 and r.json() == {"deleted": True, "id": sim["id"]}
    assert client.get(f"/api/simulations/{sim['id']}").status_code == 404
    assert client.get("/api/simulations").json() == []


def test_simulation_with_zero_trades_completes(client) -> None:
    ds = _synthetic(client, days=3, name="ThreeDays")
    st = _strategy(client).json()
    r = client.post("/api/simulations", json={"dataset_id": ds["id"], "strategy_id": st["id"]})
    assert r.status_code == 201, r.text
    sim = r.json()
    assert sim["status"] == "completed"
    assert sim["trades"] == [] and sim["events"] == []
    assert sim["metrics"]["total_trades"] == 0
    assert sim["metrics"]["final_balance"] == pytest.approx(10_000.0)
    assert sim["metrics"]["net_profit"] == pytest.approx(0.0)


def test_simulation_error_paths(client) -> None:
    ds = _synthetic(client, days=3, name="ThreeDays")
    st = _strategy(client).json()
    base = {"dataset_id": ds["id"], "strategy_id": st["id"]}

    r = client.post("/api/simulations", json={"dataset_id": 9999, "strategy_id": st["id"]})
    assert r.status_code == 404 and r.json()["detail"] == "Dataset not found"
    r = client.post("/api/simulations", json={"dataset_id": ds["id"], "strategy_id": 9999})
    assert r.status_code == 404 and r.json()["detail"] == "Strategy not found"

    r = client.post("/api/simulations", json={**base, "mode": "manual"})
    assert r.status_code == 400 and "backtest" in r.json()["detail"]

    for field, bad_value in [
        ("leverage", 2000),
        ("leverage", 0),
        ("sizing_pct", 0),
        ("max_trades_per_setup", 0),
        ("starting_balance", -5),
    ]:
        r = client.post("/api/simulations", json={**base, field: bad_value})
        assert r.status_code == 422, (field, bad_value, r.status_code, r.text)

    # A dataset with an unsupported symbol is rejected before any simulation row is saved.
    db = os.environ["JCC_DB_PATH"]
    gbp = repository.create_dataset(
        db,
        name="GBP",
        symbol="GBPUSD",
        timeframe="M15",
        source="test",
        candles=generate_synthetic_eurusd(seed=1, days=1),
    )
    r = client.post("/api/simulations", json={"dataset_id": gbp["id"], "strategy_id": st["id"]})
    assert r.status_code == 400 and "Unsupported symbol" in r.json()["detail"]
    assert client.get("/api/simulations").json() == []
