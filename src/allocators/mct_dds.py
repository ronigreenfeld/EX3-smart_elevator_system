"""Stateless Marginal Cost Time Destination Dispatch System (MCT-DDS) allocator."""

from __future__ import annotations

from src.allocators.base import (
    estimate_etas,
    find_src_dst_indices,
    match_old_to_new_indices,
)
from src.allocators.baselines import _BaseLocalAllocator
from src.models.contract import ElevatorSpec, ElevatorState, Request, Response
from src.simulator.queue_policy import IQueuePolicy, LOOKQueuePolicy


class MCTDDSAllocator(_BaseLocalAllocator):
    """Stateless marginal-cost allocator using only Request + ElevatorState[].

    Minimizes:
        Score(e, r) = T_new(e) + Delta_T_existing(e)

    Uses an O(S) two-pointer subsequence match between old_q and new_q (zero heap
    collections, 1:1 portable to embedded C++ on ESP32) to compute exact index-level
    merged stops and marginal delays.
    """

    def __init__(
        self,
        nominal_weight_kg: float = 75.0,
        weight_by_persons: bool = True,
    ) -> None:
        super().__init__(nominal_weight_kg)
        self.weight_by_persons = bool(weight_by_persons)
        self._policy = LOOKQueuePolicy()

    def queue_policy(self) -> IQueuePolicy:
        return self._policy

    def score_elevator(
        self,
        spec: ElevatorSpec,
        state: ElevatorState,
        request: Request,
        force_after_first: bool = False,
    ) -> float:
        """Compute marginal-cost score T_new + Delta_T_existing for assigning request to spec."""
        old_q = list(state.queue)
        new_q = self._policy.insert(
            start_floor=state.floor,
            queue=old_q,
            src=request.src,
            dst=request.dst,
            force_after_first=force_after_first,
        )

        # Two-pointer subsequence match BEFORE estimate_etas to get exact merged stop indices
        matched_pairs = match_old_to_new_indices(old_q, new_q)
        matched_new_indices = {new_idx for _, new_idx in matched_pairs}

        src_idx, dst_idx = find_src_dst_indices(
            new_q, request.src, request.dst, force_after_first=force_after_first
        )
        merged_indices = {idx for idx in (src_idx, dst_idx) if idx in matched_new_indices}

        etas_after = estimate_etas(
            spec, state.floor, request.time_s, new_q, merged_indices=merged_indices
        )
        t_new = etas_after[dst_idx] - request.time_s

        if not old_q:
            return t_new

        etas_before = estimate_etas(spec, state.floor, request.time_s, old_q)

        total_stop_delay = 0.0
        for old_idx, new_idx in matched_pairs:
            delay = etas_after[new_idx] - etas_before[old_idx]
            if delay > 0.0:
                total_stop_delay += delay

        persons = state.persons if state.persons is not None else 0
        w_stop = max(1.0, persons / len(old_q)) if self.weight_by_persons else 1.0
        return t_new + w_stop * total_stop_delay

    def allocate(
        self, request: Request, elevator_states: list[ElevatorState]
    ) -> Response:
        candidates, all_full = self._eligible_candidates(request, elevator_states)

        def key_fn(pair: tuple[ElevatorSpec, ElevatorState]) -> tuple[float, int, int, str]:
            spec, state = pair
            force_after = all_full and bool(state.queue)
            score = self.score_elevator(spec, state, request, force_after_first=force_after)
            return (score, len(state.queue), abs(state.floor - request.src), spec.id)

        best_spec, _ = min(candidates, key=key_fn)
        return Response(request_id=request.request_id, elevator_id=best_spec.id)
