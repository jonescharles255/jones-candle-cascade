"""Multi-timeframe strategy validation and sequential cascade state machine.

The engine consumes completed candles only. Events are ordered by close time,
with lower timeframes processed first when two close at the same instant. That
lets the last candle of a monitoring window be evaluated before the window's
closing higher-timeframe candle expires the setup.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..config import TIMEFRAMES, TIMEFRAME_ORDER
from .aggregation import aggregate_candles
from .candles import Candle
from .patterns import PATTERNS, detect_pattern, pattern_stop_loss, validate_pattern_for_direction


@dataclass(frozen=True)
class Layer:
    timeframe: str
    pattern: str


@dataclass(frozen=True)
class StrategyDefinition:
    direction: str
    layers: tuple[Layer, ...]


@dataclass(frozen=True)
class LayerConfirmation:
    layer_index: int
    timeframe: str
    pattern: str
    confirmed_at: int


@dataclass(frozen=True)
class StrategySignal:
    setup_id: str
    direction: str
    signal_ts: int
    entry_price: float
    stop_loss: float
    confirming_timeframe: str
    confirming_pattern: str
    confirmations: tuple[LayerConfirmation, ...]


@dataclass(frozen=True)
class StrategyEvent:
    ts: int
    type: str
    setup_id: str | None
    message: str


@dataclass
class _ActiveSetup:
    setup_id: str
    next_layer_index: int
    confirmed_at: int
    expiry: int
    expiry_tf: str
    confirmations: list[LayerConfirmation]


def validate_strategy(direction: str, layers: tuple[Layer, ...] | list[Layer]) -> None:
    if direction not in ("bullish", "bearish"):
        raise ValueError("Strategy direction must be 'bullish' or 'bearish'")
    if not 2 <= len(layers) <= 3:
        raise ValueError("A strategy must have exactly 2 or 3 timeframe layers")
    previous_rank = len(TIMEFRAME_ORDER)
    for i, layer in enumerate(layers, start=1):
        if layer.timeframe not in TIMEFRAMES:
            raise ValueError(f"Unknown timeframe in layer {i}: {layer.timeframe}")
        if layer.pattern not in PATTERNS:
            raise ValueError(f"Unknown pattern in layer {i}: {layer.pattern}")
        rank = TIMEFRAME_ORDER.index(layer.timeframe)
        if rank >= previous_rank:
            raise ValueError(
                f"Layer {i} timeframe ({layer.timeframe}) must be strictly lower than the previous layer"
            )
        previous_rank = rank
        validate_pattern_for_direction(layer.pattern, direction)


def evaluate_strategy(
    base_candles: list[Candle],
    base_tf: str,
    strategy: StrategyDefinition,
    strategy_id: int | str = "strategy",
    simulation_id: int | str = "sim",
) -> tuple[list[StrategySignal], list[StrategyEvent]]:
    """Evaluate a strategy over base candles and return signals and events.

    No look-ahead: higher timeframe candles are only revealed at their close
    time, and the last, possibly incomplete higher candle is never used.
    """
    validate_strategy(strategy.direction, strategy.layers)
    if base_tf not in TIMEFRAMES:
        raise ValueError(f"Unknown base timeframe: {base_tf}")
    if not base_candles:
        return [], []

    base_rank = TIMEFRAME_ORDER.index(base_tf)
    for i, layer in enumerate(strategy.layers, start=1):
        if TIMEFRAME_ORDER.index(layer.timeframe) < base_rank:
            raise ValueError(
                f"Layer {i} timeframe {layer.timeframe} is lower than the base data timeframe {base_tf}"
            )

    for prev, cur in zip(base_candles, base_candles[1:]):
        if cur.ts <= prev.ts:
            raise ValueError("Base candles must be strictly sorted ascending by timestamp")

    layer_tfs = {layer.timeframe for layer in strategy.layers}
    tfs = sorted(layer_tfs | {base_tf}, key=lambda tf: TIMEFRAME_ORDER.index(tf))
    series_data: dict[str, list[Candle]] = {
        tf: list(base_candles) if tf == base_tf else aggregate_candles(base_candles, base_tf, tf)
        for tf in tfs
    }

    # (close_time, tf_seconds, tf, candle). Lower timeframe first at ties.
    timeline: list[tuple[int, int, str, Candle]] = []
    for tf in tfs:
        sec = TIMEFRAMES[tf]
        for c in series_data[tf]:
            timeline.append((c.ts + sec, sec, tf, c))
    timeline.sort(key=lambda item: (item[0], item[1], item[2]))

    series: dict[str, list[Candle]] = {tf: [] for tf in tfs}
    signals: list[StrategySignal] = []
    events: list[StrategyEvent] = []
    active: _ActiveSetup | None = None
    first_layer = strategy.layers[0]

    for close_time, _sec, tf, candle in timeline:
        series[tf].append(candle)

        # A monitoring window closes when the next candle of the confirming
        # timeframe closes. Lower-timeframe events at this exact timestamp were
        # already processed above and could still confirm the setup.
        if active is not None and active.expiry_tf == tf and close_time >= active.expiry:
            events.append(StrategyEvent(
                ts=close_time,
                type="setup_expired",
                setup_id=active.setup_id,
                message=f"Setup {active.setup_id} expired before layer {active.next_layer_index + 1} confirmed",
            ))
            active = None

        # Layer 1: higher-timeframe pattern confirmation opens a new setup.
        if tf == first_layer.timeframe and active is None:
            idx = len(series[tf]) - 1
            if detect_pattern(series[tf], idx, first_layer.pattern):
                setup_id = f"{simulation_id}:{strategy_id}:{first_layer.timeframe}:{candle.ts}"
                expiry = close_time + TIMEFRAMES[first_layer.timeframe]
                confirmations = [LayerConfirmation(0, first_layer.timeframe, first_layer.pattern, close_time)]
                events.append(StrategyEvent(
                    ts=close_time,
                    type="setup_opened",
                    setup_id=setup_id,
                    message=f"Layer 1 {first_layer.timeframe} {first_layer.pattern} confirmed at {close_time}",
                ))
                events.append(StrategyEvent(
                    ts=close_time,
                    type="monitoring_window_opened",
                    setup_id=setup_id,
                    message=f"Monitoring {strategy.layers[1].timeframe} until {expiry}",
                ))
                active = _ActiveSetup(
                    setup_id=setup_id,
                    next_layer_index=1,
                    confirmed_at=close_time,
                    expiry=expiry,
                    expiry_tf=first_layer.timeframe,
                    confirmations=confirmations,
                )

        # Subsequent layers confirm within their monitoring window.
        if active is not None:
            next_index = active.next_layer_index
            next_layer = strategy.layers[next_index]
            if tf == next_layer.timeframe and active.confirmed_at < close_time <= active.expiry:
                idx = len(series[tf]) - 1
                if detect_pattern(series[tf], idx, next_layer.pattern):
                    confirmation = LayerConfirmation(next_index, next_layer.timeframe, next_layer.pattern, close_time)
                    active.confirmations.append(confirmation)
                    events.append(StrategyEvent(
                        ts=close_time,
                        type="layer_confirmed",
                        setup_id=active.setup_id,
                        message=f"Layer {next_index + 1} {next_layer.timeframe} {next_layer.pattern} confirmed at {close_time}",
                    ))
                    if next_index == len(strategy.layers) - 1:
                        stop = pattern_stop_loss(series[tf], idx, next_layer.pattern, strategy.direction)
                        signals.append(StrategySignal(
                            setup_id=active.setup_id,
                            direction=strategy.direction,
                            signal_ts=close_time,
                            entry_price=candle.close,
                            stop_loss=stop,
                            confirming_timeframe=tf,
                            confirming_pattern=next_layer.pattern,
                            confirmations=tuple(active.confirmations),
                        ))
                        events.append(StrategyEvent(
                            ts=close_time,
                            type="signal_generated",
                            setup_id=active.setup_id,
                            message=(
                                f"Signal {strategy.direction} at close {candle.close} "
                                f"with stop-loss {stop}"
                            ),
                        ))
                        active = None
                    else:
                        active.next_layer_index = next_index + 1
                        active.confirmed_at = close_time
                        active.expiry = close_time + TIMEFRAMES[next_layer.timeframe]
                        active.expiry_tf = next_layer.timeframe
                        events.append(StrategyEvent(
                            ts=close_time,
                            type="monitoring_window_opened",
                            setup_id=active.setup_id,
                            message=(
                                f"Monitoring layer {active.next_layer_index + 1} "
                                f"{strategy.layers[active.next_layer_index].timeframe} until {active.expiry}"
                            ),
                        ))

    return signals, events
