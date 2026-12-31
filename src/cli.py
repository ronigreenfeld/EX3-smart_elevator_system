"""Unified CLI entry point for traffic generation, simulation, and benchmarking."""

from __future__ import annotations

import argparse
from pathlib import Path

from src.allocators import (
    ESP32TcpAllocator,
    ETDAllocator,
    FCFSAllocator,
    IAllocator,
    MCTDDSAllocator,
    SCANAllocator,
)
from src.analytics import BenchmarkRunner, BenchmarkScenario, MetricsCalculator
from src.generator import RequestGenerator, TrafficProfile
from src.io import ConfigLoader, ContractValidator, OutputCsvWriter, RequestsCsvIO
from src.simulator import SimulationEngine


def _build_allocator(name: str, args: argparse.Namespace | None = None) -> IAllocator:
    key = name.lower()
    if key == "fcfs":
        return FCFSAllocator()
    if key == "scan":
        return SCANAllocator()
    if key == "etd":
        return ETDAllocator()
    if key in ("mct_dds", "mct-dds", "mctdds"):
        return MCTDDSAllocator(weight_by_persons=True)
    if key in ("mct_dds_uniform", "mct-dds-uniform"):
        return MCTDDSAllocator(weight_by_persons=False)
    if key == "esp32":
        host = getattr(args, "esp_host", "elevator-esp32.local")
        port = getattr(args, "esp_port", 5000)
        timeout_ms = getattr(args, "esp_timeout_ms", 500)
        mode = getattr(args, "esp_mode", "FALLBACK_LOCAL")
        return ESP32TcpAllocator(
            host=host,
            port=port,
            timeout_ms=timeout_ms,
            fallback_mode=mode,
        )
    raise ValueError(f"Unknown allocator: '{name}'")


def _cmd_generate(args: argparse.Namespace) -> None:
    config = ConfigLoader.load(args.config)
    gen = RequestGenerator(config)
    reqs = gen.generate(
        duration_s=args.duration,
        profile=args.profile,
        rate_per_min=args.rate,
    )
    RequestsCsvIO.write(args.output, reqs)
    print(f"Generated {len(reqs)} requests -> {args.output}")


def _cmd_simulate(args: argparse.Namespace) -> None:
    config = ConfigLoader.load(args.config)
    reqs = RequestsCsvIO.read(args.requests, building=config.building)
    allocator = _build_allocator(args.algorithm, args=args)
    res = SimulationEngine(config, allocator).run(reqs)
    OutputCsvWriter.write(args.output, res.output_rows)
    m = res.metrics
    fb_str = f" | Fallbacks={res.fallback_count}" if args.algorithm.lower() == "esp32" else ""
    print(
        f"[{args.algorithm}] Completed={m.completed_requests} | "
        f"Total TTD={m.total_ttd_s:.2f}s | Avg TTD={m.avg_ttd_s:.2f}s | "
        f"Avg WT={m.avg_wait_s:.2f}s | P95 WT={m.p95_wait_s:.2f}s | "
        f"Max WT={m.max_wait_s:.2f}s | Stops/Pax={m.stops_per_passenger:.2f} | "
        f"Stops={res.total_stops}{fb_str} -> {args.output}"
    )


def _cmd_validate(args: argparse.Namespace) -> None:
    cfg = ConfigLoader.load(args.config, validate=True, validator=ContractValidator())
    b = cfg.building
    print(
        f"VALID SimulationConfig: '{b.name}' "
        f"({len(b.floors)} floors [{b.floors.min_floor()}..{b.floors.max_floor()}], "
        f"{len(b.elevators)} elevators, seed={cfg.seed})"
    )


def _cmd_score(args: argparse.Namespace) -> None:
    rows = OutputCsvWriter.read(args.output_csv, validate=True, validator=ContractValidator())
    m = MetricsCalculator.compute(rows)
    print(
        f"VALID OutputCsvRow ({len(rows)} rows) | Completed={m.completed_requests} | "
        f"Total TTD={m.total_ttd_s:.2f}s | Avg TTD={m.avg_ttd_s:.2f}s | "
        f"Avg WT={m.avg_wait_s:.2f}s | P95 WT={m.p95_wait_s:.2f}s | "
        f"Max WT={m.max_wait_s:.2f}s | Avg Ride={m.avg_ride_s:.2f}s | "
        f"Stops/Pax={m.stops_per_passenger:.2f}"
    )


def _cmd_benchmark(args: argparse.Namespace) -> None:
    configs_dir = Path(args.configs_dir)
    office = ConfigLoader.load(configs_dir / "office_20f_4e.json")
    express = ConfigLoader.load(configs_dir / "express_tower_20f_4e.json")

    seeds = [int(s.strip()) for s in args.seeds.split(",") if s.strip()]
    specs = [
        ("Office Up-Peak", office, TrafficProfile.UP_PEAK, args.duration, 24.0),
        ("Office Down-Peak", office, TrafficProfile.DOWN_PEAK, args.duration, 24.0),
        ("Office Inter-Floor", office, TrafficProfile.INTER_FLOOR, args.duration, 20.0),
        ("Express Mixed", express, TrafficProfile.MIXED, args.duration, 24.0),
    ]
    rows = BenchmarkRunner.run_multi_seed_suite(specs, seeds=seeds)
    print(f"Multi-Seed Benchmark ({len(seeds)} seeds: {seeds}, duration={args.duration:.0f}s)\n")
    print(BenchmarkRunner.format_multi_seed_markdown_table(rows))


def _cmd_gui(args: argparse.Namespace) -> None:
    import uvicorn

    uvicorn.run("src.gui.server:app", host=args.host, port=args.port, reload=False)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="smart-elevator")
    sub = parser.add_subparsers(dest="command", required=True)

    p_gen = sub.add_parser("generate", help="Generate deterministic requests.csv from config JSON")
    p_gen.add_argument("--config", required=True, help="Path to SimulationConfig JSON")
    p_gen.add_argument("--output", required=True, help="Output requests CSV path")
    p_gen.add_argument("--duration", type=float, default=1800.0)
    p_gen.add_argument("--profile", choices=[p.value for p in TrafficProfile], default=None)
    p_gen.add_argument("--rate", type=float, default=None)
    p_gen.set_defaults(func=_cmd_generate)

    p_sim = sub.add_parser("simulate", help="Run DES simulation and write output.csv")
    p_sim.add_argument("--config", required=True, help="Path to SimulationConfig JSON")
    p_sim.add_argument("--requests", required=True, help="Input requests CSV path")
    p_sim.add_argument("--output", required=True, help="Output CSV path")
    p_sim.add_argument("--algorithm", default="mct_dds")
    p_sim.add_argument("--esp-host", default="elevator-esp32.local")
    p_sim.add_argument("--esp-port", type=int, default=5000)
    p_sim.add_argument("--esp-timeout-ms", type=int, default=500)
    p_sim.add_argument("--esp-mode", choices=["FALLBACK_LOCAL", "STRICT"], default="FALLBACK_LOCAL")
    p_sim.set_defaults(func=_cmd_simulate)

    p_bench = sub.add_parser("benchmark", help="Run allocator benchmark & ablation suite")
    p_bench.add_argument("--configs-dir", default="configs")
    p_bench.add_argument("--duration", type=float, default=900.0)
    p_bench.add_argument("--seeds", default="42,101,202,303,404")
    p_bench.set_defaults(func=_cmd_benchmark)

    p_gui = sub.add_parser("gui", help="Launch local Web GUI server")
    p_gui.add_argument("--host", default="127.0.0.1")
    p_gui.add_argument("--port", type=int, default=8000)
    p_gui.set_defaults(func=_cmd_gui)

    p_val = sub.add_parser("validate", help="Validate a SimulationConfig JSON against schema")
    p_val.add_argument("config", help="Path to SimulationConfig JSON")
    p_val.set_defaults(func=_cmd_validate)

    p_score = sub.add_parser("score", help="Validate and compute KPIs for an OutputCsvRow CSV")
    p_score.add_argument("output_csv", help="Path to output CSV file")
    p_score.set_defaults(func=_cmd_score)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
