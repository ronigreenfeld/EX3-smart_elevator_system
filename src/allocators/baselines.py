"""Baseline stateless allocators: FCFS, SCAN (LOOK), and selfish ETD."""

from __future__ import annotations

from src.allocators.base import (
    IAllocator,
    estimate_etas,
    find_src_dst_indices,
    has_capacity,
    match_old_to_new_indices,
)
from src.models.contract import (
    ElevatorSpec,
    ElevatorState,
    Request,
    Response,
    SimulationConfig,
)
from src.simulator.queue_policy import FIFOQueuePolicy, IQueuePolicy, LOOKQueuePolicy


class _BaseLocalAllocator(IAllocator):
    """Shared initialization and eligibility filtering for local allocators."""

    def __init__(self, nominal_weight_kg: float = 75.0) -> None:
        self.nominal_weight_kg = float(nominal_weight_kg)
        self._specs: dict[str, ElevatorSpec] = {}

    def initialize(self, config: SimulationConfig) -> None:
        self._specs = {e.id: e for e in config.building.elevators}

    def _eligible_candidates(
        self, request: Request, elevator_states: list[ElevatorState]
    ) -> tuple[list[tuple[ElevatorSpec, ElevatorState]], bool]:
        """Return (candidates, all_full). Prefers cars with capacity; falls back to all eligible."""
        eligible = [
            (self._specs[st.elevator_id], st)
            for st in elevator_states
            if st.elevator_id in self._specs
            and self._specs[st.elevator_id].serves(request.src, request.dst)
        ]
        if not eligible:
            raise ValueError(
                f"No eligible elevator serves {request.src} -> {request.dst} for {request.request_id}"
            )
        avail = [
            (sp, st)
            for sp, st in eligible
            if has_capacity(sp, st, self.nominal_weight_kg)
        ]
        if avail:
            return avail, False
        return eligible, True


class FCFSAllocator(_BaseLocalAllocator):
    """Naive FIFO baseline: picks the eligible car with the shortest queue."""

    def __init__(self, nominal_weight_kg: float = 75.0) -> None:
        super().__init__(nominal_weight_kg)
        self._policy = FIFOQueuePolicy()

    def queue_policy(self) -> IQueuePolicy:
        return self._policy

    def allocate(
        self, request: Request, elevator_states: list[ElevatorState]
    ) -> Response:
        candidates, _ = self._eligible_candidates(request, elevator_states)
        best_spec, _ = min(
            candidates,
            key=lambda pair: (
                len(pair[1].queue),
                abs(pair[1].floor - request.src),
                pair[0].id,
            ),
        )
        return Response(request_id=request.request_id, elevator_id=best_spec.id)


class SCANAllocator(_BaseLocalAllocator):
    """Classic directional LOOK/SCAN baseline: picks car with minimum directional distance to src."""

    def __init__(self, nominal_weight_kg: float = 75.0) -> None:
        super().__init__(nominal_weight_kg)
        self._policy = LOOKQueuePolicy()

    def queue_policy(self) -> IQueuePolicy:
        return self._policy

    @staticmethod
    def _directional_distance(spec: ElevatorSpec, state: ElevatorState, req: Request) -> float:
        call_dir = 1 if req.dst > req.src else -1
        if not state.queue:
            return float(abs(state.floor - req.src))

        car_dir = 0
        for stop in state.queue:
            if stop != state.floor:
                car_dir = 1 if stop > state.floor else -1
                break
        if car_dir == 0:
            return float(abs(state.floor - req.src))

        if car_dir == call_dir:
            ahead = (req.src >= state.floor) if car_dir == 1 else (req.src <= state.floor)
            if ahead:
                return float(abs(req.src - state.floor))
            # Must sweep to extreme and return
            span = spec.floors.max_floor() - spec.floors.min_floor()
            return float(2 * span - abs(req.src - state.floor))

        # Opposite direction: travel to current sweep end then to src
        extreme = max(state.queue) if car_dir == 1 else min(state.queue)
        return float(abs(extreme - state.floor) + abs(extreme - req.src))

    def allocate(
        self, request: Request, elevator_states: list[ElevatorState]
    ) -> Response:
        candidates, _ = self._eligible_candidates(request, elevator_states)
        best_spec, _ = min(
            candidates,
            key=lambda pair: (
                self._directional_distance(pair[0], pair[1], request),
                len(pair[1].queue),
                pair[0].id,
            ),
        )
        return Response(request_id=request.request_id, elevator_id=best_spec.id)


class ETDAllocator(_BaseLocalAllocator):
    """Selfish Estimated Time to Destination baseline: minimizes T_new(e) only."""

    def __init__(self, nominal_weight_kg: float = 75.0) -> None:
        super().__init__(nominal_weight_kg)
        self._policy = LOOKQueuePolicy()

    def queue_policy(self) -> IQueuePolicy:
        return self._policy

    def allocate(
        self, request: Request, elevator_states: list[ElevatorState]
    ) -> Response:
        candidates, all_full = self._eligible_candidates(request, elevator_states)

        def score(pair: tuple[ElevatorSpec, ElevatorState]) -> tuple[float, int, int, str]:
            spec, state = pair
            old_q = list(state.queue)
            force_after = all_full and bool(old_q)
            new_q = self._policy.insert(
                start_floor=state.floor,
                queue=old_q,
                src=request.src,
                dst=request.dst,
                force_after_first=force_after,
            )
            matched_pairs = match_old_to_new_indices(old_q, new_q)
            matched_new_indices = {new_idx for _, new_idx in matched_pairs}
            src_idx, dst_idx = find_src_dst_indices(
                new_q, request.src, request.dst, force_after_first=force_after
            )
            merged_indices = {idx for idx in (src_idx, dst_idx) if idx in matched_new_indices}
            etas = estimate_etas(
                spec, state.floor, request.time_s, new_q, merged_indices=merged_indices
            )
            t_new = etas[dst_idx] - request.time_s
            return (t_new, len(old_q), abs(state.floor - request.src), spec.id)

        best_spec, _ = min(candidates, key=score)
        return Response(request_id=request.request_id, elevator_id=best_spec.id)
