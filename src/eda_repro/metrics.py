"""Parse ORFS and LibreLane metric reports into one schema.

Key names checked against the pinned versions: ORFS `metadata.json` (written by
`flow/util/genMetrics.py`, final-stage keys prefixed with `finish__`) and LibreLane
`metrics.json` (OpenROAD metric names without stage prefix; `timing__setup__ws` is already the
minimum over corners). LibreLane does not report the clock period: it comes from the resolved
`CLOCK_PERIOD` of the run's configuration.

Times are in the PDK's library time unit (ns for most PDKs, ps for ASAP7); only relative
changes are compared, so units never mix within a case.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

PRIMARY_METRICS = ("effective_clock_period", "stdcell_area", "total_power")

_ORFS_PRIMARY = {
    "setup_ws": "finish__timing__setup__ws",
    "stdcell_area": "finish__design__instance__area__stdcell",
    "total_power": "finish__power__total",
}
_ORFS_SECONDARY = {
    "setup_tns": "finish__timing__setup__tns",
    "hold_ws": "finish__timing__hold__ws",
    "stdcell_count": "finish__design__instance__count__stdcell",
    "utilization": "finish__design__instance__utilization",
    "wirelength": "detailedroute__route__wirelength",
    "drc_errors": "detailedroute__route__drc_errors",
}
_LIBRELANE_PRIMARY = {
    "setup_ws": "timing__setup__ws",
    "stdcell_area": "design__instance__area__stdcell",
    "total_power": "power__total",
}
_LIBRELANE_SECONDARY = {
    "setup_tns": "timing__setup__tns",
    "hold_ws": "timing__hold__ws",
    "stdcell_count": "design__instance__count__stdcell",
    "utilization": "design__instance__utilization",
    "wirelength": "route__wirelength",
    "drc_errors": "route__drc_errors",
}


class MetricsError(ValueError):
    pass


@dataclass(frozen=True)
class RunMetrics:
    flow: str
    clock_period: float
    setup_ws: float
    stdcell_area: float
    total_power: float
    secondary: dict[str, float | None] = field(default_factory=dict)

    @property
    def effective_clock_period(self) -> float:
        """Target period minus worst setup slack: the period the design actually achieves."""
        return self.clock_period - self.setup_ws

    def primary(self) -> dict[str, float]:
        return {m: getattr(self, m) for m in PRIMARY_METRICS}


def _number(value: Any) -> float | None:
    """Metric value as float; ORFS writes "ERR" / "N/A" for metrics it could not extract."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _required(data: Mapping[str, Any], key: str) -> float:
    value = _number(data.get(key))
    if value is None:
        raise MetricsError(f"missing or non-numeric metric: {key}")
    return value


def orfs_clocks(data: Mapping[str, Any]) -> dict[str, float]:
    """Clocks from `constraints__clocks__details` (entries like "clk: 5.6000")."""
    clocks = {}
    for entry in data.get("constraints__clocks__details") or []:
        name, _, period = str(entry).partition(":")
        value = _number(period.strip())
        if value is None or value <= 0:
            raise MetricsError(f"invalid clock period in {entry!r}")
        clocks[name.strip()] = value
    if not clocks:
        raise MetricsError("no clock in constraints__clocks__details")
    return clocks


def orfs_clock_period(data: Mapping[str, Any], clock: str | None = None) -> float:
    """Target clock period. Several clocks are accepted when they share the period (e.g. a
    virtual clock for I/O constraints); otherwise the clock must be named explicitly."""
    clocks = orfs_clocks(data)
    if clock is not None:
        if clock not in clocks:
            raise MetricsError(f"clock {clock!r} not in {sorted(clocks)}")
        return clocks[clock]
    periods = set(clocks.values())
    if len(periods) != 1:
        raise MetricsError(f"clocks with different periods, name one: {clocks}")
    return periods.pop()


def parse_orfs(data: Mapping[str, Any], clock: str | None = None) -> RunMetrics:
    """Metrics of an ORFS run from its `metadata.json` content."""
    return RunMetrics(
        flow="orfs",
        clock_period=orfs_clock_period(data, clock),
        **{name: _required(data, key) for name, key in _ORFS_PRIMARY.items()},
        secondary={name: _number(data.get(key)) for name, key in _ORFS_SECONDARY.items()},
    )


def parse_librelane(
    data: Mapping[str, Any], clock_period: float, corner: str | None = None
) -> RunMetrics:
    """Metrics of a LibreLane run from its final `metrics.json` and resolved CLOCK_PERIOD.

    `timing__setup__ws` is the minimum over all STA corners (the slow corner dominates); with
    `corner`, the setup slack of that corner is used instead, to match ORFS's single corner.
    """
    if clock_period <= 0:
        raise MetricsError(f"invalid clock period {clock_period}")
    keys = dict(_LIBRELANE_PRIMARY)
    if corner:
        keys["setup_ws"] = f"timing__setup__ws__corner:{corner}"
    return RunMetrics(
        flow="librelane",
        clock_period=float(clock_period),
        **{name: _required(data, key) for name, key in keys.items()},
        secondary={name: _number(data.get(key)) for name, key in _LIBRELANE_SECONDARY.items()},
    )
