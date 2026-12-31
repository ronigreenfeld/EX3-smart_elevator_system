"""Benchmark and multi-seed ablation suite runner comparing stateless allocators."""

from __future__ import annotations

import statistics
import time
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Callable

from src.generator import RequestGenerator, TrafficProfile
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
    total_ttd_s: float
    avg_ttd_s: float
    avg_wait_s: float
    p95_wait_s: float
    max_wait_s: float
    avg_ride_s: float
    stops_per_passenger: float
    total_stops: int
    wall_ms: float
    avg_alloc_ms: float = 0.0
    max_alloc_ms: float = 0.0


@dataclass(frozen=True)
class MultiSeedBenchmarkRow:
    """Aggregated mean ± std metrics across multiple seeds for (scenario, allocator)."""

    scenario: str
    allocator: str
    seeds: int
    avg_ttd_mean: float
    avg_ttd_std: float
    avg_wait_mean: float
    avg_wait_std: float
    p95_wait_mean: float
    max_wait_mean: float
    stops_per_pax_mean: float
    stops_per_pax_std: float
    total_stops_mean: float
    avg_alloc_ms_mean: float = 0.0
    max_alloc_ms_max: float = 0.0


class _TimedAllocatorWrapper:
    """Lightweight proxy measuring per-call allocate() latency in milliseconds."""

    def __init__(self, inner: IAllocator) -> None:
        self._inner = inner
        self.call_durations_ms: list[float] = []

    def queue_policy(self):
        return self._inner.queue_policy()

    def initialize(self, config: SimulationConfig) -> None:
        self._inner.initialize(config)

    def allocate(self, request: Request, elevator_states):
        t0 = time.perf_counter()
        resp = self._inner.allocate(request, elevator_states)
        self.call_durations_ms.append((time.perf_counter() - t0) * 1000.0)
        return resp

    def close(self) -> None:
        self._inner.close()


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


def _mean_std(vals: list[float]) -> tuple[float, float]:
    mean = statistics.mean(vals)
    std = statistics.stdev(vals) if len(vals) > 1 else 0.0
    return mean, std


class BenchmarkRunner:
    """Executes controlled single-seed and multi-seed allocator benchmarks."""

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
                timed_alloc = _TimedAllocatorWrapper(factory())
                engine = SimulationEngine(
                    config=scenario.config,
                    allocator=timed_alloc,
                    nominal_weight_kg=nominal_weight_kg,
                )
                t0 = time.perf_counter()
                res = engine.run(scenario.requests)
                wall_ms = (time.perf_counter() - t0) * 1000.0
                m = res.metrics
                durs = timed_alloc.call_durations_ms
                avg_alloc = statistics.mean(durs) if durs else 0.0
                max_alloc = max(durs) if durs else 0.0
                rows.append(
                    BenchmarkRow(
                        scenario=scenario.name,
                        allocator=alloc_name,
                        requests=m.completed_requests,
                        total_ttd_s=m.total_ttd_s,
                        avg_ttd_s=m.avg_ttd_s,
                        avg_wait_s=m.avg_wait_s,
                        p95_wait_s=m.p95_wait_s,
                        max_wait_s=m.max_wait_s,
                        avg_ride_s=m.avg_ride_s,
                        stops_per_passenger=m.stops_per_passenger,
                        total_stops=res.total_stops,
                        wall_ms=wall_ms,
                        avg_alloc_ms=avg_alloc,
                        max_alloc_ms=max_alloc,
                    )
                )
        return rows

    @staticmethod
    def run_multi_seed_suite(
        scenario_specs: list[tuple[str, SimulationConfig, TrafficProfile, float, float]],
        seeds: list[int],
        allocator_factories: dict[str, Callable[[], IAllocator]] | None = None,
        nominal_weight_kg: float = 75.0,
    ) -> list[MultiSeedBenchmarkRow]:
        """Run each (name, base_config, profile, duration_s, rate_per_min) across all seeds."""
        factories = allocator_factories or default_allocator_factories()
        all_runs: dict[tuple[str, str], list[BenchmarkRow]] = {}

        for seed in seeds:
            scenarios: list[BenchmarkScenario] = []
            for name, base_cfg, profile, duration_s, rate_per_min in scenario_specs:
                seeded_cfg = replace(base_cfg, seed=seed)
                reqs = RequestGenerator(seeded_cfg).generate(duration_s, profile, rate_per_min)
                scenarios.append(BenchmarkScenario(name, seeded_cfg, reqs))
            for row in BenchmarkRunner.run_suite(
                scenarios, factories, nominal_weight_kg=nominal_weight_kg
            ):
                all_runs.setdefault((row.scenario, row.allocator), []).append(row)

        summary: list[MultiSeedBenchmarkRow] = []
        for name, _, _, _, _ in scenario_specs:
            for alloc_name in factories.keys():
                runs = all_runs[(name, alloc_name)]
                ttd_m, ttd_s = _mean_std([r.avg_ttd_s for r in runs])
                wt_m, wt_s = _mean_std([r.avg_wait_s for r in runs])
                p95_m, _ = _mean_std([r.p95_wait_s for r in runs])
                max_m, _ = _mean_std([r.max_wait_s for r in runs])
                sp_m, sp_s = _mean_std([r.stops_per_passenger for r in runs])
                ts_m, _ = _mean_std([float(r.total_stops) for r in runs])
                alloc_m, _ = _mean_std([r.avg_alloc_ms for r in runs])
                alloc_max = max(r.max_alloc_ms for r in runs)
                summary.append(
                    MultiSeedBenchmarkRow(
                        scenario=name,
                        allocator=alloc_name,
                        seeds=len(seeds),
                        avg_ttd_mean=ttd_m,
                        avg_ttd_std=ttd_s,
                        avg_wait_mean=wt_m,
                        avg_wait_std=wt_s,
                        p95_wait_mean=p95_m,
                        max_wait_mean=max_m,
                        stops_per_pax_mean=sp_m,
                        stops_per_pax_std=sp_s,
                        total_stops_mean=ts_m,
                        avg_alloc_ms_mean=alloc_m,
                        max_alloc_ms_max=alloc_max,
                    )
                )
        return summary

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

    @staticmethod
    def format_multi_seed_markdown_table(rows: list[MultiSeedBenchmarkRow]) -> str:
        header = (
            "| Scenario | Allocator | Avg TTD (mean ± std) | Avg WT (mean ± std) | "
            "P95 WT (s) | Max WT (s) | Stops/Pax (mean ± std) | Total Stops |"
        )
        sep = (
            "|----------|-----------|----------------------|---------------------|"
            "------------|------------|------------------------|-------------|"
        )
        lines = [header, sep]
        for r in rows:
            lines.append(
                f"| {r.scenario} | {r.allocator} | "
                f"{r.avg_ttd_mean:.2f} ± {r.avg_ttd_std:.2f} | "
                f"{r.avg_wait_mean:.2f} ± {r.avg_wait_std:.2f} | "
                f"{r.p95_wait_mean:.2f} | {r.max_wait_mean:.2f} | "
                f"{r.stops_per_pax_mean:.2f} ± {r.stops_per_pax_std:.2f} | "
                f"{r.total_stops_mean:.1f} |"
            )
        return "\n".join(lines)
