"""Stateless IAllocator interface and shared analytical ETA helpers."""

from __future__ import annotations

from abc import ABC, abstractmethod

from src.models.contract import (
    ElevatorSpec,
    ElevatorState,
    Request,
    Response,
    SimulationConfig,
)
from src.simulator.kinematics import Kinematics
from src.simulator.queue_policy import IQueuePolicy


def has_capacity(
    spec: ElevatorSpec, state: ElevatorState, nominal_weight_kg: float = 75.0
) -> bool:
    """Conservative stateless capacity check from ElevatorState."""
    persons = state.persons if state.persons is not None else 0
    load_kg = state.load_kg if state.load_kg is not None else 0.0
    return (persons + 1 <= spec.max_persons) and (
        load_kg + nominal_weight_kg <= spec.max_weight_kg + 1e-9
    )


def match_old_to_new_indices(
    old_q: list[int], new_q: list[int]
) -> list[tuple[int, int]]:
    """Two-pointer O(S) subsequence match mapping each stop in old_q to its index in new_q."""
    matched: list[tuple[int, int]] = []
    j = 0
    for i, old_floor in enumerate(old_q):
        while j < len(new_q) and new_q[j] != old_floor:
            j += 1
        if j < len(new_q):
            matched.append((i, j))
            j += 1
    return matched


def find_src_dst_indices(
    queue: list[int], src: int, dst: int, force_after_first: bool = False
) -> tuple[int, int]:
    """Locate earliest valid (src_idx, dst_idx) with src_idx < dst_idx, safe under force_after_first."""
    if force_after_first:
        for i in range(1, len(queue)):
            if queue[i] == src:
                for j in range(i + 1, len(queue)):
                    if queue[j] == dst:
                        return i, j
    for i in range(len(queue)):
        if queue[i] == src:
            for j in range(i + 1, len(queue)):
                if queue[j] == dst:
                    return i, j
    raise ValueError(f"Pair ({src} -> {dst}) not found in order in queue {queue}")


def estimate_etas(
    spec: ElevatorSpec,
    start_floor: int,
    start_time_s: float,
    queue: list[int],
    merged_indices: set[int] | None = None,
) -> list[float]:
    """Estimate arrival/service completion ETAs for each stop in queue.

    Uses exact analytical rest-to-rest Kinematics.travel_time and expected dwell
    (door_open_s + boarding_time_s.mean + door_close_s). Stop indices in merged_indices
    incur one extra boarding_time_s.mean (representing an additional passenger
    sharing that specific existing stop without adding a new door cycle).
    """
    etas: list[float] = []
    t = start_time_s
    curr = start_floor
    merged = merged_indices or set()

    for idx, stop in enumerate(queue):
        if stop != curr:
            t += Kinematics.travel_time(
                abs(stop - curr),
                spec.max_speed_floors_per_s,
                spec.acceleration_floors_per_s2,
            )
        t += spec.door_open_s + spec.boarding_time_s.mean
        if idx in merged:
            t += spec.boarding_time_s.mean
        etas.append(t)
        t += spec.door_close_s
        curr = stop
    return etas


class IAllocator(ABC):
    """Stateless real-time elevator allocation contract."""

    @abstractmethod
    def queue_policy(self) -> IQueuePolicy:
        """Return the queue ordering policy paired with this allocator."""

    @abstractmethod
    def initialize(self, config: SimulationConfig) -> None:
        """Receive static building/elevator specifications before simulation starts."""

    @abstractmethod
    def allocate(
        self, request: Request, elevator_states: list[ElevatorState]
    ) -> Response:
        """Return an irrevocable elevator assignment from stateless snapshots."""

    def close(self) -> None:
        """Release resources (e.g., network sockets)."""
