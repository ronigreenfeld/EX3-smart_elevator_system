"""Universal simulation invariant tests across all configs and baseline allocators."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.allocators import (
    ETDAllocator,
    FCFSAllocator,
    IAllocator,
    MCTDDSAllocator,
    SCANAllocator,
)
from src.generator import RequestGenerator, TrafficProfile
from src.io import ConfigLoader, ContractValidator, OutputCsvWriter
from src.models import OutputEvent
from src.simulator import ElevatorCar, SimulationEngine

CONFIGS_DIR = Path(__file__).resolve().parents[1] / "configs"


def _make_allocator(name: str) -> IAllocator:
    if name == "fcfs":
        return FCFSAllocator()
    if name == "scan":
        return SCANAllocator()
    if name == "etd":
        return ETDAllocator()
    if name == "mct_dds":
        return MCTDDSAllocator()
    raise ValueError(name)


@pytest.mark.parametrize(
    "config_name",
    [
        "office_20f_4e.json",
        "express_tower_20f_4e.json",
        "residential_basement_10f_2e.json",
    ],
)
@pytest.mark.parametrize("alloc_name", ["fcfs", "scan", "etd", "mct_dds"])
def test_simulation_invariants_and_determinism(
    config_name: str, alloc_name: str, tmp_path: Path
) -> None:
    validator = ContractValidator()
    config = ConfigLoader.load(CONFIGS_DIR / config_name, validator=validator)
    requests = RequestGenerator(config).generate(
        duration_s=300.0, profile=TrafficProfile.MIXED, rate_per_min=18.0
    )
    assert len(requests) > 0

    def observe_capacity(cars: list[ElevatorCar], now_s: float) -> None:
        for car in cars:
            # Hard capacity & non-negativity invariant
            assert 0 <= car.persons <= car.spec.max_persons
            assert 0.0 <= car.load_kg <= car.spec.max_weight_kg + 1e-9
            # Every ElevatorState snapshot must be schema-valid (integer floor!)
            validator.validate_elevator_state(car.to_state(now_s).to_dict())

    res1 = SimulationEngine(config, _make_allocator(alloc_name)).run(
        requests, state_observer=observe_capacity
    )
    res2 = SimulationEngine(config, _make_allocator(alloc_name)).run(requests)

    # 1. Strict byte-exact determinism
    out1 = tmp_path / f"{config_name}_{alloc_name}_1.csv"
    out2 = tmp_path / f"{config_name}_{alloc_name}_2.csv"
    OutputCsvWriter.write(out1, res1.output_rows, validator=validator)
    OutputCsvWriter.write(out2, res2.output_rows, validator=validator)
    assert out1.read_bytes() == out2.read_bytes()

    # 2. Passenger conservation & causal/spatial consistency
    by_req: dict[str, dict[OutputEvent, object]] = {}
    for row in res1.output_rows:
        validator.validate_output_row(row.to_dict())
        bucket = by_req.setdefault(row.request_id, {})
        assert row.event not in bucket, f"Duplicate {row.event} for {row.request_id}"
        bucket[row.event] = row

    assert set(by_req.keys()) == {r.request_id for r in requests}
    specs = {e.id: e for e in config.building.elevators}

    for req in requests:
        ev = by_req[req.request_id]
        assert set(ev.keys()) == {OutputEvent.ASSIGN, OutputEvent.PICKUP, OutputEvent.DROPOFF}
        r_a = ev[OutputEvent.ASSIGN]
        r_p = ev[OutputEvent.PICKUP]
        r_d = ev[OutputEvent.DROPOFF]

        assert r_a.elevator_id == r_p.elevator_id == r_d.elevator_id
        assert r_a.time_s == pytest.approx(req.time_s)
        assert r_a.time_s <= r_p.time_s < r_d.time_s
        assert r_a.floor == req.src
        assert r_p.floor == req.src
        assert r_d.floor == req.dst
        assert specs[r_a.elevator_id].serves(req.src, req.dst)
