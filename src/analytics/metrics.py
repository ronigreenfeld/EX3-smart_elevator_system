"""KPI metrics calculation from OutputCsvRow logs."""

from __future__ import annotations

import math
from dataclasses import dataclass

from src.models.contract import OutputCsvRow, OutputEvent


@dataclass(frozen=True)
class SimulationMetrics:
    """Aggregated performance KPIs for a simulation run."""

    completed_requests: int
    avg_ttd_s: float
    avg_wait_s: float
    p95_wait_s: float
    max_wait_s: float
    avg_ride_s: float
    unique_stops: int
    stops_per_passenger: float


class MetricsCalculator:
    """Computes standard DDS KPIs directly from OutputCsvRow records."""

    @staticmethod
    def _percentile(sorted_vals: list[float], pct: float) -> float:
        if not sorted_vals:
            return 0.0
        idx = (len(sorted_vals) - 1) * pct
        lo = math.floor(idx)
        hi = math.ceil(idx)
        if lo == hi:
            return sorted_vals[lo]
        return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (idx - lo)

    @staticmethod
    def compute(output_rows: list[OutputCsvRow]) -> SimulationMetrics:
        by_req: dict[str, dict[OutputEvent, OutputCsvRow]] = {}
        stop_keys: set[tuple[str, int, float]] = set()

        for row in output_rows:
            by_req.setdefault(row.request_id, {})[row.event] = row
            if row.event in (OutputEvent.PICKUP, OutputEvent.DROPOFF):
                stop_keys.add((row.elevator_id, row.floor, round(row.time_s, 3)))

        waits: list[float] = []
        rides: list[float] = []
        ttds: list[float] = []

        for events in by_req.values():
            if (
                OutputEvent.ASSIGN in events
                and OutputEvent.PICKUP in events
                and OutputEvent.DROPOFF in events
            ):
                t_a = events[OutputEvent.ASSIGN].time_s
                t_p = events[OutputEvent.PICKUP].time_s
                t_d = events[OutputEvent.DROPOFF].time_s
                waits.append(t_p - t_a)
                rides.append(t_d - t_p)
                ttds.append(t_d - t_a)

        n = len(ttds)
        if n == 0:
            return SimulationMetrics(
                completed_requests=0,
                avg_ttd_s=0.0,
                avg_wait_s=0.0,
                p95_wait_s=0.0,
                max_wait_s=0.0,
                avg_ride_s=0.0,
                unique_stops=0,
                stops_per_passenger=0.0,
            )

        waits_sorted = sorted(waits)
        unique_stops = len(stop_keys)
        return SimulationMetrics(
            completed_requests=n,
            avg_ttd_s=sum(ttds) / n,
            avg_wait_s=sum(waits) / n,
            p95_wait_s=MetricsCalculator._percentile(waits_sorted, 0.95),
            max_wait_s=waits_sorted[-1],
            avg_ride_s=sum(rides) / n,
            unique_stops=unique_stops,
            stops_per_passenger=unique_stops / n,
        )
