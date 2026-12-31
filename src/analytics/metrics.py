"""KPI metrics calculation from OutputCsvRow logs."""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass

from src.models.contract import OutputCsvRow, OutputEvent


@dataclass(frozen=True)
class SimulationMetrics:
    """Aggregated performance KPIs for a simulation run."""

    completed_requests: int
    total_ttd_s: float
    avg_ttd_s: float
    avg_wait_s: float
    p95_wait_s: float
    max_wait_s: float
    avg_ride_s: float
    unique_stops: int
    stops_per_passenger: float  # Mean intermediate stops experienced strictly between PICKUP & DROPOFF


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
        # Unique stop events per car: (elevator_id, floor, rounded_time_s) -> exact time_s
        stop_map: dict[tuple[str, int, float], float] = {}

        for row in output_rows:
            by_req.setdefault(row.request_id, {})[row.event] = row
            if row.event in (OutputEvent.PICKUP, OutputEvent.DROPOFF):
                key = (row.elevator_id, row.floor, round(row.time_s, 3))
                if key not in stop_map:
                    stop_map[key] = row.time_s

        # Build sorted stop timestamps per elevator for O(log S) intermediate-stop counting
        stops_by_car: dict[str, list[float]] = {}
        for (eid, _, _), exact_t in stop_map.items():
            stops_by_car.setdefault(eid, []).append(exact_t)
        for times in stops_by_car.values():
            times.sort()

        waits: list[float] = []
        rides: list[float] = []
        ttds: list[float] = []
        intermediate_stops: list[int] = []

        eps = 1e-6
        for events in by_req.values():
            if (
                OutputEvent.ASSIGN in events
                and OutputEvent.PICKUP in events
                and OutputEvent.DROPOFF in events
            ):
                r_a = events[OutputEvent.ASSIGN]
                r_p = events[OutputEvent.PICKUP]
                r_d = events[OutputEvent.DROPOFF]
                t_a, t_p, t_d = r_a.time_s, r_p.time_s, r_d.time_s
                waits.append(t_p - t_a)
                rides.append(t_d - t_p)
                ttds.append(t_d - t_a)

                car_stops = stops_by_car.get(r_p.elevator_id, [])
                lo = bisect.bisect_right(car_stops, t_p + eps)
                hi = bisect.bisect_left(car_stops, t_d - eps)
                intermediate_stops.append(max(0, hi - lo))

        n = len(ttds)
        if n == 0:
            return SimulationMetrics(
                completed_requests=0,
                total_ttd_s=0.0,
                avg_ttd_s=0.0,
                avg_wait_s=0.0,
                p95_wait_s=0.0,
                max_wait_s=0.0,
                avg_ride_s=0.0,
                unique_stops=0,
                stops_per_passenger=0.0,
            )

        waits_sorted = sorted(waits)
        total_ttd = sum(ttds)
        return SimulationMetrics(
            completed_requests=n,
            total_ttd_s=total_ttd,
            avg_ttd_s=total_ttd / n,
            avg_wait_s=sum(waits) / n,
            p95_wait_s=MetricsCalculator._percentile(waits_sorted, 0.95),
            max_wait_s=waits_sorted[-1],
            avg_ride_s=sum(rides) / n,
            unique_stops=len(stop_map),
            stops_per_passenger=sum(intermediate_stops) / n,
        )
