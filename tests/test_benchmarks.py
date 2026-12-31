"""Quantitative benchmark and ablation tests comparing MCT-DDS against FCFS, SCAN, and ETD."""

from __future__ import annotations

from pathlib import Path

from src.allocators import FCFSAllocator
from src.analytics import BenchmarkRunner, BenchmarkScenario
from src.generator import RequestGenerator, TrafficProfile
from src.io import ConfigLoader
from src.simulator import SimulationEngine

CONFIGS_DIR = Path(__file__).resolve().parents[1] / "configs"


def test_fcfs_up_peak_has_no_queue_explosion() -> None:
    """Regression test: blocked lobby passengers must not cause exponential queue duplication."""
    office = ConfigLoader.load(CONFIGS_DIR / "office_20f_4e.json")
    reqs = RequestGenerator(office).generate(600.0, TrafficProfile.UP_PEAK, 24.0)
    res = SimulationEngine(office, FCFSAllocator()).run(reqs)
    assert res.metrics.completed_requests == len(reqs)
    # Must be well below 4 stops per request (bug produced >25 stops/req)
    assert res.total_stops < len(reqs) * 4


def test_mct_dds_outperforms_fcfs_scan_and_etd_on_benchmarks() -> None:
    office = ConfigLoader.load(CONFIGS_DIR / "office_20f_4e.json")
    express = ConfigLoader.load(CONFIGS_DIR / "express_tower_20f_4e.json")

    scenarios = [
        BenchmarkScenario(
            "Office Up-Peak",
            office,
            RequestGenerator(office).generate(600.0, TrafficProfile.UP_PEAK, 24.0),
        ),
        BenchmarkScenario(
            "Office Down-Peak",
            office,
            RequestGenerator(office).generate(600.0, TrafficProfile.DOWN_PEAK, 24.0),
        ),
        BenchmarkScenario(
            "Office Inter-Floor",
            office,
            RequestGenerator(office).generate(600.0, TrafficProfile.INTER_FLOOR, 20.0),
        ),
        BenchmarkScenario(
            "Express Mixed",
            express,
            RequestGenerator(express).generate(600.0, TrafficProfile.MIXED, 24.0),
        ),
    ]

    rows = BenchmarkRunner.run_suite(scenarios)
    by_key = {(r.scenario, r.allocator): r for r in rows}

    # Across every scenario, MCT-DDS must beat FCFS, SCAN, AND selfish ETD on Avg TTD
    for sc in scenarios:
        mct = by_key[(sc.name, "MCT-DDS")]
        fcfs = by_key[(sc.name, "FCFS")]
        scan = by_key[(sc.name, "SCAN")]
        etd = by_key[(sc.name, "ETD")]
        assert mct.avg_ttd_s < fcfs.avg_ttd_s, f"{sc.name}: MCT-DDS did not beat FCFS"
        assert mct.avg_ttd_s < scan.avg_ttd_s, f"{sc.name}: MCT-DDS did not beat SCAN"
        assert mct.avg_ttd_s < etd.avg_ttd_s, f"{sc.name}: MCT-DDS did not beat ETD"
