"""Shared queue ordering policies used identically by ElevatorCar and allocators."""

from __future__ import annotations

from abc import ABC, abstractmethod


def _dedupe_consecutive(floors: list[int]) -> list[int]:
    if not floors:
        return []
    out = [floors[0]]
    for f in floors[1:]:
        if f != out[-1]:
            out.append(f)
    return out


class IQueuePolicy(ABC):
    """Defines how a new (src, dst) pair is inserted into an elevator's stop queue."""

    @abstractmethod
    def insert(
        self,
        start_floor: int,
        queue: list[int],
        src: int,
        dst: int,
        force_after_first: bool = False,
    ) -> list[int]:
        """Return a new stop queue with src appearing before dst."""

    @abstractmethod
    def insert_stop(
        self,
        start_floor: int,
        queue: list[int],
        stop: int,
    ) -> list[int]:
        """Insert a single destination stop into queue without re-adding start_floor."""


class FIFOQueuePolicy(IQueuePolicy):
    """First-Come, First-Served stop ordering (appends src then dst)."""

    def insert(
        self,
        start_floor: int,
        queue: list[int],
        src: int,
        dst: int,
        force_after_first: bool = False,
    ) -> list[int]:
        new_q = list(queue)
        if not new_q:
            return _dedupe_consecutive([src, dst])
        if new_q[-1] != src:
            new_q.append(src)
        if new_q[-1] != dst:
            new_q.append(dst)
        return _dedupe_consecutive(new_q)

    def insert_stop(
        self,
        start_floor: int,
        queue: list[int],
        stop: int,
    ) -> list[int]:
        new_q = list(queue)
        if not new_q or new_q[-1] != stop:
            new_q.append(stop)
        return _dedupe_consecutive(new_q)


class LOOKQueuePolicy(IQueuePolicy):
    """Directional LOOK stop ordering with duplicate-stop merging and src-before-dst guarantee."""

    def insert(
        self,
        start_floor: int,
        queue: list[int],
        src: int,
        dst: int,
        force_after_first: bool = False,
    ) -> list[int]:
        if force_after_first and queue:
            head = queue[0]
            tail = self.insert(head, queue[1:], src, dst, force_after_first=False)
            return _dedupe_consecutive([head] + tail)

        if not queue:
            return _dedupe_consecutive([src, dst])

        # Determine current sweep direction from first non-trivial stop
        direction = 0
        for stop in queue:
            if stop != start_floor:
                direction = 1 if stop > start_floor else -1
                break
        if direction == 0:
            direction = 1 if dst > src else -1

        # Partition existing queue into up to 3 directional sweeps (curr, opp, next)
        curr_sweep: list[int] = []
        opp_sweep: list[int] = []
        next_sweep: list[int] = []

        phase = 0  # 0=curr, 1=opp, 2=next
        prev = start_floor
        for stop in queue:
            if phase == 0:
                if (direction == 1 and stop >= prev) or (direction == -1 and stop <= prev):
                    curr_sweep.append(stop)
                else:
                    phase = 1
                    opp_sweep.append(stop)
            elif phase == 1:
                if (direction == 1 and stop <= prev) or (direction == -1 and stop >= prev):
                    opp_sweep.append(stop)
                else:
                    phase = 2
                    next_sweep.append(stop)
            else:
                next_sweep.append(stop)
            prev = stop

        call_dir = 1 if dst > src else -1

        def _is_ahead_in_curr(floor: int) -> bool:
            return (floor >= start_floor) if direction == 1 else (floor <= start_floor)

        # Place src and dst into the earliest directional sweep preserving src before dst
        if call_dir == direction:
            if _is_ahead_in_curr(src):
                curr_sweep.append(src)
                curr_sweep.append(dst)
            else:
                next_sweep.append(src)
                next_sweep.append(dst)
        else:
            # Call goes in opposite direction (-direction): serve on the reverse sweep
            opp_sweep.append(src)
            opp_sweep.append(dst)

        # Sort each sweep in its travel direction and deduplicate within each sweep
        curr_sorted = sorted(set(curr_sweep), reverse=(direction == -1))
        opp_sorted = sorted(set(opp_sweep), reverse=(direction == 1))
        next_sorted = sorted(set(next_sweep), reverse=(direction == -1))

        merged = _dedupe_consecutive(curr_sorted + opp_sorted + next_sorted)

        # Defensive invariant check: guarantee src appears before dst
        if not self._src_precedes_dst(merged, src, dst):
            if merged and merged[-1] == src:
                merged.append(dst)
            else:
                merged.extend([src, dst])
            merged = _dedupe_consecutive(merged)

        return merged

    def insert_stop(
        self,
        start_floor: int,
        queue: list[int],
        stop: int,
    ) -> list[int]:
        if not queue:
            return [stop]

        direction = 0
        for s in queue:
            if s != start_floor:
                direction = 1 if s > start_floor else -1
                break
        if direction == 0:
            direction = 1 if stop >= start_floor else -1

        curr_sweep: list[int] = []
        opp_sweep: list[int] = []
        next_sweep: list[int] = []

        phase = 0
        prev = start_floor
        for s in queue:
            if phase == 0:
                if (direction == 1 and s >= prev) or (direction == -1 and s <= prev):
                    curr_sweep.append(s)
                else:
                    phase = 1
                    opp_sweep.append(s)
            elif phase == 1:
                if (direction == 1 and s <= prev) or (direction == -1 and s >= prev):
                    opp_sweep.append(s)
                else:
                    phase = 2
                    next_sweep.append(s)
            else:
                next_sweep.append(s)
            prev = s

        ahead = (stop >= start_floor) if direction == 1 else (stop <= start_floor)
        if ahead:
            curr_sweep.append(stop)
        else:
            opp_sweep.append(stop)

        curr_sorted = sorted(set(curr_sweep), reverse=(direction == -1))
        opp_sorted = sorted(set(opp_sweep), reverse=(direction == 1))
        next_sorted = sorted(set(next_sweep), reverse=(direction == -1))
        return _dedupe_consecutive(curr_sorted + opp_sorted + next_sorted)

    @staticmethod
    def _src_precedes_dst(queue: list[int], src: int, dst: int) -> bool:
        try:
            src_idx = queue.index(src)
        except ValueError:
            return False
        for i in range(src_idx + 1, len(queue)):
            if queue[i] == dst:
                return True
        return False
