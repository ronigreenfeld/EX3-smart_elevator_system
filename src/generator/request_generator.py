"""Seeded Poisson request generator driven by SimulationConfig."""

from __future__ import annotations

import random
from enum import Enum

from src.models.contract import Request, SimulationConfig


class TrafficProfile(str, Enum):
    """Supported traffic generation regimes."""

    UP_PEAK = "up_peak"
    DOWN_PEAK = "down_peak"
    INTER_FLOOR = "inter_floor"
    MIXED = "mixed"
    BURST = "burst"


class RequestGenerator:
    """Generates deterministic, service-feasible Requests from a SimulationConfig."""

    def __init__(self, config: SimulationConfig) -> None:
        self.config = config
        self._building = config.building
        self._lobby = self._building.lobby_floor()

        # Precompute all valid (src, dst) pairs served by at least one elevator
        all_floors = self._building.floors.sorted_floors
        self._all_pairs: list[tuple[int, int]] = []
        self._from_lobby_pairs: list[tuple[int, int]] = []
        self._to_lobby_pairs: list[tuple[int, int]] = []
        self._inter_floor_pairs: list[tuple[int, int]] = []

        for src in all_floors:
            for dst in all_floors:
                if src == dst:
                    continue
                if self._building.eligible_elevators(src, dst):
                    pair = (src, dst)
                    self._all_pairs.append(pair)
                    if src == self._lobby:
                        self._from_lobby_pairs.append(pair)
                    elif dst == self._lobby:
                        self._to_lobby_pairs.append(pair)
                    else:
                        self._inter_floor_pairs.append(pair)

        if not self._all_pairs:
            raise ValueError(
                f"Building '{self._building.name}' has no serviceable (src, dst) floor pairs"
            )

    def _default_profile(self) -> TrafficProfile:
        meta = self._building.metadata
        if meta and meta.building_type == "hospital":
            return TrafficProfile.INTER_FLOOR
        return TrafficProfile.MIXED

    def _default_rate_per_min(self) -> float:
        meta = self._building.metadata
        if meta and meta.occupants is not None and meta.occupants > 0:
            return max(6.0, min(40.0, meta.occupants * 0.03))
        return 12.0

    def _pick_pair(self, rng: random.Random, profile: TrafficProfile) -> tuple[int, int]:
        u = rng.random()
        if profile in (TrafficProfile.UP_PEAK, TrafficProfile.BURST):
            if u < 0.80 and self._from_lobby_pairs:
                return rng.choice(self._from_lobby_pairs)
            if self._inter_floor_pairs:
                return rng.choice(self._inter_floor_pairs)
            return rng.choice(self._all_pairs)

        if profile == TrafficProfile.DOWN_PEAK:
            if u < 0.80 and self._to_lobby_pairs:
                return rng.choice(self._to_lobby_pairs)
            if self._inter_floor_pairs:
                return rng.choice(self._inter_floor_pairs)
            return rng.choice(self._all_pairs)

        if profile == TrafficProfile.INTER_FLOOR:
            if self._inter_floor_pairs:
                return rng.choice(self._inter_floor_pairs)
            return rng.choice(self._all_pairs)

        # MIXED: 40% from lobby, 35% to lobby, 25% inter-floor
        if u < 0.40 and self._from_lobby_pairs:
            return rng.choice(self._from_lobby_pairs)
        if u < 0.75 and self._to_lobby_pairs:
            return rng.choice(self._to_lobby_pairs)
        if self._inter_floor_pairs:
            return rng.choice(self._inter_floor_pairs)
        return rng.choice(self._all_pairs)

    def generate(
        self,
        duration_s: float = 1800.0,
        profile: TrafficProfile | str | None = None,
        rate_per_min: float | None = None,
    ) -> list[Request]:
        """Generate a monotonically ordered list of Requests over [0, duration_s)."""
        if duration_s <= 0:
            raise ValueError("duration_s must be positive")

        active_profile = (
            TrafficProfile(profile) if profile is not None else self._default_profile()
        )
        base_rate_per_min = (
            float(rate_per_min) if rate_per_min is not None else self._default_rate_per_min()
        )
        if base_rate_per_min <= 0:
            raise ValueError("rate_per_min must be positive")

        rng = random.Random(self.config.seed)
        base_lambda = base_rate_per_min / 60.0  # arrivals per second

        burst_start = duration_s * 0.40
        burst_end = duration_s * 0.60

        requests: list[Request] = []
        t = 0.0
        idx = 1

        while True:
            lam = (
                base_lambda * 3.0
                if active_profile == TrafficProfile.BURST and burst_start <= t <= burst_end
                else base_lambda
            )
            t += rng.expovariate(lam)
            rounded_t = round(t, 3)
            if rounded_t >= duration_s:
                break
            src, dst = self._pick_pair(rng, active_profile)
            requests.append(
                Request(
                    request_id=f"R{idx:04d}",
                    time_s=rounded_t,
                    src=src,
                    dst=dst,
                )
            )
            idx += 1

        return requests
