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


def find_src_dst_indices(
    queue: list[int], src: int, dst: int, force_after_first: bool = False
) -> tuple[int, int]:
    """Locate (src_idx, dst_idx) in queue with src_idx < dst_idx, safe under force_after_first."""
    if force_after_first and src in queue[1:]:
        src_idx = queue.index(src, 1)
    else:
        src_idx = queue.index(src, 0)
    dst_idx = next(i for i in range(src_idx + 1, len(queue)) if queue[i] == dst)
    return src_idx, dst_idx


def estimate_etas(
    spec: ElevatorSpec,
    start_floor: int,
    start_time_s: float,
    queue: list[int],
    merged_stops: set[int] | None = None,
) -> list[float]:
    """Estimate arrival/service completion ETAs for each stop in queue.

    Uses exact analytical rest-to-rest Kinematics.travel_time and expected dwell
    (door_open_s + boarding_time_s.mean + door_close_s). Stops in merged_stops
    incur one extra boarding_time_s.mean (representing an additional passenger
    sharing an existing stop without adding a new door cycle).
    """
    etas: list[float] = []
    t = start_time_s
    curr = start_floor
    merged = merged_stops or set()

    for stop in queue:
        if stop != curr:
            t += Kinematics.travel_time(
                abs(stop - curr),
                spec.max_speed_floors_per_s,
                spec.acceleration_floors_per_s2,
            )
        t += spec.door_open_s + spec.boarding_time_s.mean
        if stop in merged:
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
