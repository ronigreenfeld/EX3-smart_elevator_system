"""Benchmark and ablation suite runner comparing stateless allocators."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

from src.models.contract import Request, SimulationConfig

if TYPE_CHECKING:
    from src.allocators.base import IAllocator


@dataclass(frozen=True)
class BenchmarkScenario:
    """Named benchmark workload pairing a SimulationConfig with its generated Requests."""

    name: str
    config: SimulationConfig
    requests: list[Request]


@dataclass(frozen=True)
class BenchmarkRow:
    """Single (scenario, allocator) evaluation result."""

    scenario: str
    allocator: str
    requests: int
    avg_ttd_s: float
    avg_wait_s: float
    p95_wait_s: float
    max_wait_s: float
    avg_ride_s: float
    stops_per_passenger: float
    total_stops: int
    wall_ms: float


def default_allocator_factories() -> dict[str, Callable[[], IAllocator]]:
    """Standard comparison suite: FCFS, SCAN, ETD, MCT-DDS (uniform), MCT-DDS (weighted)."""
    from src.allocators import (
        ETDAllocator,
        FCFSAllocator,
        MCTDDSAllocator,
        SCANAllocator,
    )

    return {
        "FCFS": FCFSAllocator,
        "SCAN": SCANAllocator,
        "ETD": ETDAllocator,
        "MCT-DDS (uniform)": lambda: MCTDDSAllocator(weight_by_persons=False),
        "MCT-DDS": lambda: MCTDDSAllocator(weight_by_persons=True),
    }


class BenchmarkRunner:
    """Executes controlled multi-scenario allocator benchmarks."""

    @staticmethod
    def run_suite(
        scenarios: list[BenchmarkScenario],
        allocator_factories: dict[str, Callable[[], IAllocator]] | None = None,
        nominal_weight_kg: float = 75.0,
    ) -> list[BenchmarkRow]:
        from src.simulator import SimulationEngine

        factories = allocator_factories or default_allocator_factories()
        rows: list[BenchmarkRow] = []

        for scenario in scenarios:
            for alloc_name, factory in factories.items():
                allocator = factory()
                engine = SimulationEngine(
                    config=scenario.config,
                    allocator=allocator,
                    nominal_weight_kg=nominal_weight_kg,
                )
                t0 = time.perf_counter()
                res = engine.run(scenario.requests)
                wall_ms = (time.perf_counter() - t0) * 1000.0
                m = res.metrics
                rows.append(
                    BenchmarkRow(
                        scenario=scenario.name,
                        allocator=alloc_name,
                        requests=m.completed_requests,
                        avg_ttd_s=m.avg_ttd_s,
                        avg_wait_s=m.avg_wait_s,
                        p95_wait_s=m.p95_wait_s,
                        max_wait_s=m.max_wait_s,
                        avg_ride_s=m.avg_ride_s,
                        stops_per_passenger=m.stops_per_passenger,
                        total_stops=res.total_stops,
                        wall_ms=wall_ms,
                    )
                )
        return rows

    @staticmethod
    def format_markdown_table(rows: list[BenchmarkRow]) -> str:
        header = (
            "| Scenario | Allocator | Reqs | Avg TTD (s) | Avg WT (s) | "
            "P95 WT (s) | Max WT (s) | Avg Ride (s) | Stops/Pax | Total Stops |"
        )
        sep = (
            "|----------|-----------|------|-------------|------------|"
            "------------|------------|--------------|-----------|-------------|"
        )
        lines = [header, sep]
        for r in rows:
            lines.append(
                f"| {r.scenario} | {r.allocator} | {r.requests} | "
                f"{r.avg_ttd_s:.2f} | {r.avg_wait_s:.2f} | {r.p95_wait_s:.2f} | "
                f"{r.max_wait_s:.2f} | {r.avg_ride_s:.2f} | "
                f"{r.stops_per_passenger:.2f} | {r.total_stops} |"
            )
        return "\n".join(lines)
