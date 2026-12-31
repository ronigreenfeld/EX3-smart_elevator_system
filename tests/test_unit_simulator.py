"""Unit tests for Kinematics, IQueuePolicy, ElevatorCar state machine, and M2 edge fixes."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from src.allocators import ETDAllocator, FCFSAllocator, SCANAllocator, find_src_dst_indices
from src.generator import RequestGenerator, TrafficProfile
from src.io import ConfigLoader, ContractValidationError, OutputCsvWriter, RequestsCsvIO
from src.models import (
    BoardingTimeSpec,
    BuildingSpec,
    ElevatorSpec,
    FloorSet,
    OutputEvent,
    Request,
    SimulationConfig,
)
from src.simulator import (
    CarStatus,
    ElevatorCar,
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


def test_insert_stop_never_creates_phantom_current_floor() -> None:
    fifo = FIFOQueuePolicy()
    look = LOOKQueuePolicy()

    # Car at floor 5 heading up to 10; onboard passenger wants to go down to 2
    assert fifo.insert_stop(5, [10], 2) == [10, 2]
    assert 5 not in fifo.insert_stop(5, [10], 2)

    q_look = look.insert_stop(5, [10], 2)
    assert q_look == [10, 2]
    assert 5 not in q_look


def test_door_closing_reopens_on_same_floor_call() -> None:
    """Single-car config: call arriving at current_floor during DOOR_CLOSING must reopen doors."""
    single_car_config = SimulationConfig(
        seed=1,
        building=BuildingSpec(
            name="SingleCarTest",
            floors=FloorSet.from_json({"min": 0, "max": 10}),
            elevators=(
                ElevatorSpec(
                    id="E1",
                    floors=FloorSet.from_json({"min": 0, "max": 10}),
                    initial_floor=0,
                    max_weight_kg=800.0,
                    max_persons=10,
                    door_open_s=2.0,
                    door_close_s=2.0,
                    max_speed_floors_per_s=2.0,
                    acceleration_floors_per_s2=1.0,
                    boarding_time_s=BoardingTimeSpec(mean=1.0, std=0.0, min=1.0),
                ),
            ),
        ),
    )
    # R0001 at t=0.0: DOOR_OPENING [0..2], BOARDING [2..3], DOOR_CLOSING [3..5]
    # R0002 arrives at t=4.0 (strictly during DOOR_CLOSING at floor 0!)
    reqs = [
        Request("R0001", 0.0, 0, 5),
        Request("R0002", 4.0, 0, 8),
    ]

    transitions: list[CarStatus] = []

    def record_status(cars: list[ElevatorCar], _: float) -> None:
        st = cars[0].status
        if not transitions or transitions[-1] != st:
            transitions.append(st)

    res = SimulationEngine(single_car_config, ETDAllocator()).run(
        reqs, state_observer=record_status
    )
    assert res.metrics.completed_requests == 2
    # Both assigned to E1
    assigns = [r for r in res.output_rows if r.event == OutputEvent.ASSIGN]
    assert all(r.elevator_id == "E1" for r in assigns)
    # Explicitly verify DOOR_CLOSING -> DOOR_OPENING occurred before MOVING
    first_moving_idx = transitions.index(CarStatus.MOVING)
    reopen_pair = any(
        transitions[i] == CarStatus.DOOR_CLOSING and transitions[i + 1] == CarStatus.DOOR_OPENING
        for i in range(first_moving_idx)
    )
    assert reopen_pair, f"Expected DOOR_CLOSING -> DOOR_OPENING before MOVING, got {transitions}"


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


def test_find_src_dst_indices_force_after_first_edge_cases() -> None:
    # Case A: old_q = [5], src=5, dst=10 -> deduped new_q = [5, 10]; must not raise ValueError
    assert find_src_dst_indices([5, 10], 5, 10, force_after_first=True) == (0, 1)
    # Case B: old_q = [5, 2], src=5, dst=10 -> new_q = [5, 2, 5, 10]; must pick index 2, not 0
    assert find_src_dst_indices([5, 2, 5, 10], 5, 10, force_after_first=True) == (2, 3)
    # Case C: normal (not full) -> picks earliest src
    assert find_src_dst_indices([5, 2, 5, 10], 5, 10, force_after_first=False) == (0, 3)


def test_request_generator_strict_upper_bound_after_rounding() -> None:
    config = ConfigLoader.load(CONFIGS_DIR / "office_20f_4e.json")
    gen = RequestGenerator(config)
    reqs = gen.generate(duration_s=10.0, profile=TrafficProfile.BURST, rate_per_min=300.0)
    assert all(0.0 <= r.time_s < 10.0 for r in reqs)
