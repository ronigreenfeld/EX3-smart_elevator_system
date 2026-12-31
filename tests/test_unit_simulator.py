"""Unit tests for Kinematics, IQueuePolicy, ElevatorCar state machine, and M2 edge fixes."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from src.allocators import ETDAllocator, FCFSAllocator, SCANAllocator
from src.generator import RequestGenerator, TrafficProfile
from src.io import ConfigLoader, ContractValidationError, OutputCsvWriter, RequestsCsvIO
from src.models import FloorSet, OutputEvent, Request
from src.simulator import (
    CarStatus,
    FIFOQueuePolicy,
    Kinematics,
    LOOKQueuePolicy,
    SimulationEngine,
)

CONFIGS_DIR = Path(__file__).resolve().parents[1] / "configs"


def test_kinematics_triangular_and_trapezoidal_profiles() -> None:
    # v_max = 2.0, a = 1.0 => d_crit = v^2 / a = 4.0
    # Triangular: delta = 1.0 < 4.0 => 2 * sqrt(1 / 1) = 2.0
    assert Kinematics.travel_time(1.0, 2.0, 1.0) == pytest.approx(2.0)
    # Boundary: delta = 4.0 => 4/2 + 2/1 = 4.0 == 2*sqrt(4)
    assert Kinematics.travel_time(4.0, 2.0, 1.0) == pytest.approx(4.0)
    # Trapezoidal: delta = 10.0 >= 4.0 => 10/2 + 2/1 = 7.0
    assert Kinematics.travel_time(10.0, 2.0, 1.0) == pytest.approx(7.0)
    # Zero distance
    assert Kinematics.travel_time(0.0, 2.0, 1.0) == 0.0


def test_kinematics_analytical_position_and_velocity_exact_endpoints() -> None:
    seg = Kinematics.build_segment(
        start_time_s=10.0,
        start_pos=0.0,
        start_vel=0.0,
        target_floor=10,
        max_speed=2.0,
        accel=1.0,
    )
    assert seg.duration_s == pytest.approx(7.0)
    assert seg.arrival_time_s == pytest.approx(17.0)

    # Start
    pos0, vel0 = seg.position_and_velocity(10.0)
    assert pos0 == pytest.approx(0.0)
    assert vel0 == pytest.approx(0.0)

    # Midpoint (t=13.5s, cruising at v=2.0, pos=5.0)
    pos_mid, vel_mid = seg.position_and_velocity(13.5)
    assert pos_mid == pytest.approx(5.0)
    assert vel_mid == pytest.approx(2.0)

    # Exact arrival (zero overshoot)
    pos_end, vel_end = seg.position_and_velocity(17.0)
    assert pos_end == pytest.approx(10.0)
    assert vel_end == pytest.approx(0.0)


def test_next_committable_floor_respects_braking_distance() -> None:
    fs = FloorSet.from_json({"min": 0, "max": 20})
    # Moving UP at pos=3.7, vel=2.0, accel=1.0 => d_brake = 2.0 => stop_pos = 5.7 => floor 6
    assert Kinematics.next_committable_floor(3.7, 2.0, 1.0, fs, target_floor=10) == 6
    # Moving DOWN at pos=8.3, vel=-2.0, accel=1.0 => d_brake = 2.0 => stop_pos = 6.3 => floor 6
    assert Kinematics.next_committable_floor(8.3, -2.0, 1.0, fs, target_floor=0) == 6
    # Stationary at pos=4.0 => floor 4
    assert Kinematics.next_committable_floor(4.0, 0.0, 1.0, fs) == 4


def test_fifo_vs_look_queue_policies_differ() -> None:
    fifo = FIFOQueuePolicy()
    look = LOOKQueuePolicy()

    # Car at floor 0 heading to 10; new call (3 -> 7)
    q_fifo = fifo.insert(0, [10], 3, 7)
    q_look = look.insert(0, [10], 3, 7)

    assert q_fifo == [10, 3, 7]  # True FIFO
    assert q_look == [3, 7, 10]  # True LOOK


def test_look_policy_merges_shared_stops_and_preserves_src_before_dst() -> None:
    look = LOOKQueuePolicy()
    # Shared src=0 and shared dst=12
    q = look.insert(0, [0, 12], 0, 12)
    assert q == [0, 12]

    # Opposite direction call (15 -> 2) while sweeping up [5, 10]
    q2 = look.insert(0, [5, 10], 15, 2)
    assert q2.index(15) < q2.index(2)
    assert q2 == [5, 10, 15, 2]

    # force_after_first keeps head untouched
    q3 = look.insert(0, [8, 12], 0, 5, force_after_first=True)
    assert q3[0] == 8
    assert q3.index(0) < q3.index(5)


def test_door_closing_reopens_on_same_floor_call() -> None:
    """Call arriving at current_floor during DOOR_CLOSING must cleanly reopen, not move 0 floors."""
    config = ConfigLoader.load(CONFIGS_DIR / "office_20f_4e.json")
    # R1 boards at floor 0 (t=0 -> door_open=2.0 -> boarding ~1.2 -> door_closing starts ~3.2, ends ~5.2)
    # R2 arrives at t=4.0 (right during DOOR_CLOSING at floor 0!) going to floor 10
    reqs = [
        Request("R0001", 0.0, 0, 5),
        Request("R0002", 4.0, 0, 10),
    ]
    engine = SimulationEngine(config, ETDAllocator())
    res = engine.run(reqs)
    assert res.metrics.completed_requests == 2


def test_simultaneous_identical_time_requests_do_not_crash_heapq() -> None:
    config = ConfigLoader.load(CONFIGS_DIR / "office_20f_4e.json")
    reqs = [
        Request(f"R{i:04d}", 1.000, 0, (i % 15) + 1)
        for i in range(1, 21)
    ]
    for alloc in (FCFSAllocator(), SCANAllocator(), ETDAllocator()):
        res = SimulationEngine(config, alloc).run(reqs)
        assert res.metrics.completed_requests == 20


def test_malformed_csv_raises_contract_validation_error(tmp_path: Path) -> None:
    # Bad integer value
    bad_val = tmp_path / "bad_val.csv"
    bad_val.write_text("request_id,time_s,src,dst\nR0001,1.0,abc,5\n", encoding="utf-8")
    with pytest.raises(ContractValidationError, match="line 2"):
        RequestsCsvIO.read(bad_val)

    # Extra comma/column
    extra_col = tmp_path / "extra_col.csv"
    extra_col.write_text("request_id,time_s,src,dst\nR0001,1.0,0,5,EXTRA\n", encoding="utf-8")
    with pytest.raises(ContractValidationError, match="extra or missing columns"):
        RequestsCsvIO.read(extra_col)

    # Missing column in output CSV
    bad_out = tmp_path / "bad_out.csv"
    bad_out.write_text(
        "request_id,time_s,src,dst,elevator_id,event,floor\nR0001,1.0,0,5,E1,ASSIGN\n",
        encoding="utf-8",
    )
    with pytest.raises(ContractValidationError, match="extra or missing columns"):
        OutputCsvWriter.read(bad_out)


def test_request_generator_strict_upper_bound_after_rounding() -> None:
    config = ConfigLoader.load(CONFIGS_DIR / "office_20f_4e.json")
    gen = RequestGenerator(config)
    reqs = gen.generate(duration_s=10.0, profile=TrafficProfile.BURST, rate_per_min=300.0)
    assert all(0.0 <= r.time_s < 10.0 for r in reqs)
