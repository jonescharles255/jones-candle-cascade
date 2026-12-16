"""Cascade state-machine tests: validation, windows, expiry and no look-ahead."""
from __future__ import annotations

import pytest

from app.domain.candles import Candle
from app.domain.datasets import generate_synthetic_eurusd
from app.domain.strategy import (
    Layer,
    StrategyDefinition,
    evaluate_strategy,
    validate_strategy,
)
from tests.helpers import (
    BASE_TS,
    H,
    M15,
    bearish_setup_candles,
    bullish_setup_candles,
    flat_m15,
)

BULL_STRATEGY = StrategyDefinition(
    "bullish", (Layer("H4", "bullish_engulfing"), Layer("M15", "bullish_engulfing"))
)
BEAR_STRATEGY = StrategyDefinition(
    "bearish", (Layer("H4", "bearish_engulfing"), Layer("M15", "bearish_engulfing"))
)


def test_validate_strategy_accepts_two_and_three_layers() -> None:
    validate_strategy("bullish", (Layer("H4", "hammer"), Layer("M15", "bullish_engulfing")))
    validate_strategy(
        "bearish",
        (
            Layer("D1", "bearish_engulfing"),
            Layer("H1", "shooting_star"),
            Layer("M15", "bearish_pin_bar"),
        ),
    )


@pytest.mark.parametrize(
    ("direction", "layers", "fragment"),
    [
        ("sideways", (Layer("H4", "hammer"), Layer("M15", "hammer")), "direction"),
        ("bullish", (Layer("H4", "hammer"),), "2 or 3"),
        (
            "bullish",
            (Layer("D1", "hammer"), Layer("H4", "hammer"), Layer("H1", "hammer"), Layer("M15", "hammer")),
            "2 or 3",
        ),
        ("bullish", (Layer("H4", "hammer"), Layer("H4", "hammer")), "strictly lower"),
        ("bullish", (Layer("M15", "hammer"), Layer("H4", "hammer")), "strictly lower"),
        ("bullish", (Layer("H2", "hammer"), Layer("M15", "hammer")), "Unknown timeframe"),
        ("bullish", (Layer("H4", "nope"), Layer("M15", "hammer")), "Unknown pattern"),
        ("bullish", (Layer("H4", "doji"), Layer("M15", "hammer")), "neutral"),
        ("bullish", (Layer("H4", "shooting_star"), Layer("M15", "hammer")), "strategy direction"),
    ],
)
def test_validate_strategy_rejects_bad_definitions(direction, layers, fragment) -> None:
    with pytest.raises(ValueError, match=fragment):
        validate_strategy(direction, layers)


def test_bullish_cascade_signal() -> None:
    candles, T = bullish_setup_candles()
    signals, events = evaluate_strategy(candles, "M15", BULL_STRATEGY, strategy_id="strat", simulation_id="sim")
    assert [e.type for e in events] == [
        "setup_opened",
        "monitoring_window_opened",
        "layer_confirmed",
        "signal_generated",
    ]
    assert [e.ts for e in events] == [T, T, T + 1800, T + 1800]
    assert len(signals) == 1
    signal = signals[0]
    assert signal.direction == "bullish"
    assert signal.signal_ts == T + 1800
    assert signal.entry_price == 1.1070
    assert signal.stop_loss == 1.0985
    assert signal.confirming_timeframe == "M15"
    assert signal.confirming_pattern == "bullish_engulfing"
    assert signal.setup_id == f"sim:strat:H4:{BASE_TS + 4 * H}"
    assert [(c.layer_index, c.timeframe, c.pattern, c.confirmed_at) for c in signal.confirmations] == [
        (0, "H4", "bullish_engulfing", T),
        (1, "M15", "bullish_engulfing", T + 1800),
    ]
    assert {e.setup_id for e in events} == {signal.setup_id}


def test_bearish_cascade_signal() -> None:
    candles, T = bearish_setup_candles()
    signals, events = evaluate_strategy(candles, "M15", BEAR_STRATEGY)
    assert [e.type for e in events] == [
        "setup_opened",
        "monitoring_window_opened",
        "layer_confirmed",
        "signal_generated",
    ]
    assert len(signals) == 1
    assert signals[0].direction == "bearish"
    assert signals[0].signal_ts == T + 1800
    assert signals[0].entry_price == 1.0990
    assert signals[0].stop_loss == 1.1070


def test_setup_expires_when_window_closes_without_confirmation() -> None:
    candles, T = bullish_setup_candles()
    data = list(candles[:32]) + flat_m15(T, 16, 1.1060)
    signals, events = evaluate_strategy(data, "M15", BULL_STRATEGY, strategy_id="s", simulation_id="sim")
    assert signals == []
    assert [e.type for e in events] == ["setup_opened", "monitoring_window_opened", "setup_expired"]
    assert events[-1].ts == T + 4 * H
    assert events[0].setup_id == events[-1].setup_id


def test_last_candle_of_window_confirms_before_expiry() -> None:
    candles, T = bullish_setup_candles()
    data = list(candles[:32]) + flat_m15(T, 14, 1.1030)
    data.append(Candle(T + 14 * M15, 1.1080, 1.1085, 1.1015, 1.1020, 1.0))
    data.append(Candle(T + 15 * M15, 1.1020, 1.1095, 1.1015, 1.1090, 1.0))
    signals, events = evaluate_strategy(data, "M15", BULL_STRATEGY, strategy_id="s", simulation_id="sim")
    assert [e.type for e in events] == [
        "setup_opened",
        "monitoring_window_opened",
        "layer_confirmed",
        "signal_generated",
    ]
    assert "setup_expired" not in [e.type for e in events]
    assert events[-1].ts == T + 4 * H
    assert len(signals) == 1
    assert signals[0].signal_ts == T + 4 * H
    assert signals[0].entry_price == 1.1090
    assert signals[0].stop_loss == 1.1015


def test_no_look_ahead_on_every_prefix_of_crafted_scenario() -> None:
    candles, _T = bullish_setup_candles()
    full_signals, full_events = evaluate_strategy(candles, "M15", BULL_STRATEGY, strategy_id="s", simulation_id="sim")
    for cut in range(1, len(candles) + 1):
        prefix = candles[:cut]
        last_close = prefix[-1].ts + M15
        signals, events = evaluate_strategy(prefix, "M15", BULL_STRATEGY, strategy_id="s", simulation_id="sim")
        expected_events = [e for e in full_events if e.ts <= last_close]
        expected_signals = [s for s in full_signals if s.signal_ts <= last_close]
        assert events == expected_events, f"events differ at cut={cut}"
        assert signals == expected_signals, f"signals differ at cut={cut}"


def test_appending_future_data_does_not_change_past_results() -> None:
    three_days = generate_synthetic_eurusd(seed=42, days=3)
    four_days = generate_synthetic_eurusd(seed=42, days=4)
    assert four_days[: len(three_days)] == three_days
    cutoff = three_days[-1].ts + M15
    full_signals, full_events = evaluate_strategy(four_days, "M15", BULL_STRATEGY, strategy_id="s", simulation_id="sim")
    past_signals, past_events = evaluate_strategy(three_days, "M15", BULL_STRATEGY, strategy_id="s", simulation_id="sim")
    assert past_events == [e for e in full_events if e.ts <= cutoff]
    assert past_signals == [s for s in full_signals if s.signal_ts <= cutoff]


def test_rejects_bad_base_input() -> None:
    candles, _T = bullish_setup_candles()
    with pytest.raises(ValueError, match="lower than the base"):
        evaluate_strategy(candles, "D1", BULL_STRATEGY)
    with pytest.raises(ValueError, match="Unknown base timeframe"):
        evaluate_strategy(candles, "H2", BULL_STRATEGY)
    swapped = list(candles)
    swapped[5], swapped[25] = swapped[25], swapped[5]
    with pytest.raises(ValueError, match="strictly sorted"):
        evaluate_strategy(swapped, "M15", BULL_STRATEGY)
    assert evaluate_strategy([], "M15", BULL_STRATEGY) == ([], [])
