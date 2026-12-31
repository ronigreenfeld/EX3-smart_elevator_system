"""Unit tests for MCTDDSAllocator (zero-division guard, clustering, persons weighting, all-full)."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.allocators import MCTDDSAllocator, estimate_etas, match_old_to_new_indices
from src.io import ConfigLoader
from src.models import ElevatorState, Request

CONFIGS_DIR = Path(__file__).resolve().parents[1] / "configs"


def test_mct_dds_empty_queue_zero_division_guard() -> None:
    config = ConfigLoader.load(CONFIGS_DIR / "office_20f_4e.json")
    alloc = MCTDDSAllocator()
    alloc.initialize(config)

    states = [
        ElevatorState("E1", 0.0, 0, (), persons=0, load_kg=0.0),
        ElevatorState("E2", 0.0, 10, (), persons=0, load_kg=0.0),
    ]
    req = Request("R0001", 0.0, 0, 12)
    resp = alloc.allocate(req, states)
    assert resp.elevator_id == "E1"


def test_mct_dds_prefers_shared_destination_car() -> None:
    """E1 already stops at (0, 12); E2 stops at (0, 15). Call (0 -> 12) must cluster into E1."""
    config = ConfigLoader.load(CONFIGS_DIR / "office_20f_4e.json")
    alloc = MCTDDSAllocator()
    alloc.initialize(config)

    states = [
        ElevatorState("E1", 0.0, 0, (0, 12), persons=2, load_kg=150.0),
        ElevatorState("E2", 0.0, 0, (0, 15), persons=2, load_kg=150.0),
    ]
    req = Request("R0001", 0.0, 0, 12)
    resp = alloc.allocate(req, states)
    assert resp.elevator_id == "E1"


def test_mct_dds_persons_weighting_penalizes_crowded_car() -> None:
    """E1 and E2 have identical queues [0, 15], but E1 carries 8 persons vs E2's 1 person.

    Inserting a new intermediate stop (0 -> 7) delays E1's 8 passengers far more than E2's 1.
    """
    config = ConfigLoader.load(CONFIGS_DIR / "office_20f_4e.json")
    alloc = MCTDDSAllocator(weight_by_persons=True)
    alloc.initialize(config)

    st_crowded = ElevatorState("E1", 0.0, 0, (0, 15), persons=8, load_kg=600.0)
    st_light = ElevatorState("E2", 0.0, 0, (0, 15), persons=1, load_kg=75.0)
    req = Request("R0001", 0.0, 0, 7)

    s_crowded = alloc.score_elevator(config.building.elevators[0], st_crowded, req)
    s_light = alloc.score_elevator(config.building.elevators[1], st_light, req)
    assert s_crowded > s_light

    resp = alloc.allocate(req, [st_crowded, st_light])
    assert resp.elevator_id == "E2"


def test_mct_dds_all_full_edge_case_returns_valid_car() -> None:
    config = ConfigLoader.load(CONFIGS_DIR / "office_20f_4e.json")
    alloc = MCTDDSAllocator()
    alloc.initialize(config)

    states = [
        ElevatorState("E1", 10.0, 5, (5, 2), persons=10, load_kg=750.0),
        ElevatorState("E2", 10.0, 5, (5,), persons=10, load_kg=750.0),
    ]
    req = Request("R0001", 10.0, 5, 12)
    resp = alloc.allocate(req, states)
    assert resp.request_id == "R0001"
    assert resp.elevator_id in {"E1", "E2"}


def test_two_pointer_match_preserves_order_with_duplicate_floors() -> None:
    # old_q = [10, 5] (up to 10 then down to 5); new call (5 -> 8) yields [5, 8, 10, 5]
    # Old stop at 5 (index 1) MUST match new index 3, NOT new index 0!
    matched = match_old_to_new_indices([10, 5], [5, 8, 10, 5])
    assert matched == [(0, 2), (1, 3)]


def test_merged_indices_only_penalizes_actually_merged_stop() -> None:
    config = ConfigLoader.load(CONFIGS_DIR / "office_20f_4e.json")
    spec = config.building.elevators[0]
    # old_q = [5, 10], new_q = [5, 10, 5, 2] -> index 2 (floor 5) is NEW, not merged
    etas_no_merge = estimate_etas(spec, 0, 0.0, [5, 10, 5, 2], merged_indices=set())
    etas_idx0_only = estimate_etas(spec, 0, 0.0, [5, 10, 5, 2], merged_indices={0})
    # Index 0 gets +mean, and the extra dwell propagates; index 2 does NOT get a second +mean
    diff_at_0 = etas_idx0_only[0] - etas_no_merge[0]
    diff_at_2 = etas_idx0_only[2] - etas_no_merge[2]
    assert diff_at_0 == pytest.approx(diff_at_2)  # only one extra boarding_time_s.mean total
