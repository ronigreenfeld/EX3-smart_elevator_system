"""Stateless Marginal Cost Time Destination Dispatch System (MCT-DDS) allocator."""

from __future__ import annotations

from collections import defaultdict

from src.allocators.base import estimate_etas, find_src_dst_indices
from src.allocators.baselines import _BaseLocalAllocator
from src.models.contract import ElevatorSpec, ElevatorState, Request, Response
from src.simulator.queue_policy import IQueuePolicy, LOOKQueuePolicy


class MCTDDSAllocator(_BaseLocalAllocator):
    """Stateless marginal-cost allocator using only Request + ElevatorState[].

    Minimizes:
        Score(e, r) = T_new(e) + Delta_T_existing(e)

    where Delta_T_existing(e) sums the marginal ETA delay imposed on every
    existing stop in elevator e's queue, weighted by:
        w_stop(e) = max(1.0, persons_e / |Q_before|)   (when |Q_before| > 0)
    and Delta_T_existing(e) = 0.0 when |Q_before| == 0.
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
        merged = {f for f in (request.src, request.dst) if f in old_q}
        etas_after = estimate_etas(spec, state.floor, request.time_s, new_q, merged_stops=merged)

        _, dst_idx = find_src_dst_indices(
            new_q, request.src, request.dst, force_after_first=force_after_first
        )
        t_new = etas_after[dst_idx] - request.time_s

        if not old_q:
            return t_new

        etas_before = estimate_etas(spec, state.floor, request.time_s, old_q)

        # Match each occurrence of a floor in old_q to its corresponding occurrence in new_q
        after_by_floor: dict[int, list[float]] = defaultdict(list)
        for floor, eta in zip(new_q, etas_after):
            after_by_floor[floor].append(eta)

        seen_counts: dict[int, int] = defaultdict(int)
        total_stop_delay = 0.0
        for floor, eta_before in zip(old_q, etas_before):
            occ = seen_counts[floor]
            seen_counts[floor] += 1
            after_list = after_by_floor[floor]
            eta_after = after_list[occ] if occ < len(after_list) else after_list[-1]
            delay = eta_after - eta_before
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
