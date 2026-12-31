"""Unit tests for FloorSet, BoardingTimeSpec, and RequestGenerator."""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from src.generator import RequestGenerator, TrafficProfile
from src.io import ConfigLoader, ContractValidator
from src.models import BoardingTimeSpec, FloorSet

CONFIGS_DIR = Path(__file__).resolve().parents[1] / "configs"


def test_floorset_range_and_list() -> None:
    fs_range = FloorSet.from_json({"min": -2, "max": 3})
    assert fs_range.sorted_floors == (-2, -1, 0, 1, 2, 3)
    assert fs_range.contains(-2)
    assert not fs_range.contains(4)
    assert fs_range.to_json() == {"min": -2, "max": 3}

    fs_list = FloorSet.from_json([5, 0, 2, -1])
    assert fs_list.sorted_floors == (-1, 0, 2, 5)
    assert fs_list.to_json() == [-1, 0, 2, 5]
    assert fs_list.nearest_in_direction(1.2, +1) == 2
    assert fs_list.nearest_in_direction(1.2, -1) == 0
    assert fs_list.nearest_in_direction(1.2, +1, bound_floor=2) == 2
    assert fs_list.nearest_in_direction(0.4, 0) == 0


def test_floorset_rejects_invalid_inputs() -> None:
    with pytest.raises(ValueError):
        FloorSet.from_json({"min": 5, "max": 2})
    with pytest.raises(ValueError):
        FloorSet.from_json([])
    with pytest.raises(ValueError):
        FloorSet.from_json([0, 1, 1])


def test_boarding_time_spec_clamps_to_min() -> None:
    spec = BoardingTimeSpec(mean=1.0, std=2.0, min=0.5)
    rng = random.Random(123)
    samples = [spec.sample(rng) for _ in range(200)]
    assert all(s >= 0.5 for s in samples)

    zero_std = BoardingTimeSpec(mean=1.2, std=0.0, min=0.5)
    assert zero_std.sample(rng) == 1.2


@pytest.mark.parametrize(
    "config_name",
    [
        "office_20f_4e.json",
        "express_tower_20f_4e.json",
        "residential_basement_10f_2e.json",
    ],
)
@pytest.mark.parametrize("profile", list(TrafficProfile))
def test_generator_produces_valid_serviceable_deterministic_requests(
    config_name: str, profile: TrafficProfile
) -> None:
    validator = ContractValidator()
    config = ConfigLoader.load(CONFIGS_DIR / config_name, validator=validator)
    gen = RequestGenerator(config)

    run1 = gen.generate(duration_s=600.0, profile=profile, rate_per_min=15.0)
    run2 = gen.generate(duration_s=600.0, profile=profile, rate_per_min=15.0)

    assert run1 == run2  # strict determinism
    assert len(run1) > 0

    prev_t = -1.0
    for req in run1:
        validator.validate_request(req.to_dict(), building=config.building)
        assert req.time_s >= prev_t
        assert req.src != req.dst
        assert len(config.building.eligible_elevators(req.src, req.dst)) >= 1
        prev_t = req.time_s


def test_up_peak_bias_from_lobby() -> None:
    config = ConfigLoader.load(CONFIGS_DIR / "office_20f_4e.json")
    gen = RequestGenerator(config)
    reqs = gen.generate(duration_s=1800.0, profile=TrafficProfile.UP_PEAK, rate_per_min=20.0)
    lobby = config.building.lobby_floor()
    from_lobby_ratio = sum(1 for r in reqs if r.src == lobby) / len(reqs)
    assert from_lobby_ratio > 0.65
