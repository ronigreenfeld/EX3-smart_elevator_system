"""Edge-case and saturation stress tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.allocators import ETDAllocator, FCFSAllocator, MCTDDSAllocator, SCANAllocator
from src.io import ConfigLoader
from src.models import OutputEvent, Request
from src.simulator import ElevatorCar, SimulationEngine

CONFIGS_DIR = Path(__file__).resolve().parents[1] / "configs"


@pytest.mark.parametrize("alloc_cls", [FCFSAllocator, SCANAllocator, ETDAllocator, MCTDDSAllocator])
def test_100_call_lobby_burst_saturation_no_loss_no_overflow(alloc_cls) -> None:
    """100 passengers arrive at lobby within 10s; all cars saturate and must retry cleanly."""
    config = ConfigLoader.load(CONFIGS_DIR / "office_20f_4e.json")
    reqs = [
        Request(f"B{i:04d}", round((i % 100) * 0.1, 3), 0, (i % 20) + 1)
        for i in range(100)
    ]

    max_seen_persons = 0

    def check_cap(cars: list[ElevatorCar], _: float) -> None:
        nonlocal max_seen_persons
        for c in cars:
            assert 0 <= c.persons <= c.spec.max_persons
            assert 0.0 <= c.load_kg <= c.spec.max_weight_kg + 1e-9
            max_seen_persons = max(max_seen_persons, c.persons)

    res = SimulationEngine(config, alloc_cls()).run(reqs, state_observer=check_cap)
    assert res.metrics.completed_requests == 100
    assert max_seen_persons == 10  # Cars truly hit full capacity and handled overflow safely


def test_weight_bound_elevator_caps_below_max_persons() -> None:
    """R2 in residential_basement_10f_2e.json has max_persons=6, max_weight_kg=300 (max 4 pax @ 75kg)."""
    config = ConfigLoader.load(CONFIGS_DIR / "residential_basement_10f_2e.json")
    # 12 simultaneous calls from floor 0 to floor 8 (eligible for both R1 and R2)
    reqs = [Request(f"W{i:04d}", 0.0, 0, 8) for i in range(12)]

    r2_max_persons = 0

    def check_r2(cars: list[ElevatorCar], _: float) -> None:
        nonlocal r2_max_persons
        for c in cars:
            assert 0 <= c.persons <= c.spec.max_persons
            assert 0.0 <= c.load_kg <= c.spec.max_weight_kg + 1e-9
            if c.spec.id == "R2":
                r2_max_persons = max(r2_max_persons, c.persons)

    res = SimulationEngine(config, ETDAllocator(), nominal_weight_kg=75.0).run(
        reqs, state_observer=check_r2
    )
    assert res.metrics.completed_requests == 12
    assert r2_max_persons <= 4  # 4 * 75kg = 300kg <= 300kg; 5th person must be blocked


def test_express_tower_strict_floor_zoning() -> None:
    """Verify local cars never serve floors 11-20 and express cars never serve floors 1-10."""
    config = ConfigLoader.load(CONFIGS_DIR / "express_tower_20f_4e.json")
    reqs = [
        Request("E0001", 0.0, 0, 18),  # Express only (X1/X2)
        Request("E0002", 1.0, 0, 6),   # Local only (L1/L2)
        Request("E0003", 2.0, 19, 12), # Express only
        Request("E0004", 3.0, 9, 2),   # Local only
    ]
    res = SimulationEngine(config, ETDAllocator()).run(reqs)
    assigns = {r.request_id: r.elevator_id for r in res.output_rows if r.event == OutputEvent.ASSIGN}
    assert assigns["E0001"] in {"X1", "X2"}
    assert assigns["E0002"] in {"L1", "L2"}
    assert assigns["E0003"] in {"X1", "X2"}
    assert assigns["E0004"] in {"L1", "L2"}
