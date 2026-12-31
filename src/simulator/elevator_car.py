"""ElevatorCar physical state machine with analytical segment motion and full-car safety."""

from __future__ import annotations

import random
from dataclasses import dataclass
from enum import Enum

from src.models.contract import (
    ElevatorSpec,
    ElevatorState,
    OutputCsvRow,
    OutputEvent,
    Request,
)
from src.simulator.kinematics import Kinematics, MotionSegment
from src.simulator.queue_policy import IQueuePolicy


class CarStatus(str, Enum):
    """Discrete operational states of an elevator car."""

    IDLE = "IDLE"
    MOVING = "MOVING"
    DOOR_OPENING = "DOOR_OPENING"
    BOARDING = "BOARDING"
    DOOR_CLOSING = "DOOR_CLOSING"


class PassengerStatus(str, Enum):
    """Lifecycle states of a simulated passenger."""

    WAITING = "WAITING"
    ONBOARD = "ONBOARD"
    COMPLETED = "COMPLETED"


@dataclass
class Passenger:
    """Internal simulator representation of an assigned passenger."""

    request: Request
    elevator_id: str
    weight_kg: float
    status: PassengerStatus = PassengerStatus.WAITING
    pickup_time_s: float | None = None
    dropoff_time_s: float | None = None


class ElevatorCar:
    """Simulates a single elevator car with exact analytical motion and capacity enforcement."""

    def __init__(self, spec: ElevatorSpec, queue_policy: IQueuePolicy) -> None:
        self.spec = spec
        self.queue_policy = queue_policy
        self.status: CarStatus = CarStatus.IDLE
        self.current_floor: int = spec.initial_floor
        self.queue: list[int] = []
        self.onboard: list[Passenger] = []
        self.waiting_assigned: list[Passenger] = []
        self.motion_segment: MotionSegment | None = None
        self.event_token: int = 0  # Monotonic token to invalidate stale scheduled DES events
        self.total_stops: int = 0

    @property
    def persons(self) -> int:
        return len(self.onboard)

    @property
    def load_kg(self) -> float:
        return sum(p.weight_kg for p in self.onboard)

    def can_board(self, weight_kg: float) -> bool:
        return (self.persons + 1 <= self.spec.max_persons) and (
            self.load_kg + weight_kg <= self.spec.max_weight_kg + 1e-9
        )

    def has_servable_passenger_at(self, floor: int) -> bool:
        """Return True if anyone can alight OR board at floor right now."""
        if any(p.request.dst == floor for p in self.onboard):
            return True
        return any(
            p.request.src == floor and self.can_board(p.weight_kg)
            for p in self.waiting_assigned
        )

    def position_and_velocity(self, now_s: float) -> tuple[float, float]:
        """Exact analytical (position, signed_velocity) at time now_s."""
        if self.status == CarStatus.MOVING and self.motion_segment is not None:
            return self.motion_segment.position_and_velocity(now_s)
        return float(self.current_floor), 0.0

    def next_committable_floor(self, now_s: float) -> int:
        """Return the nearest valid integer floor where the car can physically stop."""
        if self.status != CarStatus.MOVING or self.motion_segment is None:
            return self.current_floor
        pos, vel = self.motion_segment.position_and_velocity(now_s)
        return Kinematics.next_committable_floor(
            pos=pos,
            velocity=vel,
            accel=self.spec.acceleration_floors_per_s2,
            floor_set=self.spec.floors,
            target_floor=self.motion_segment.target_floor,
        )

    def to_state(self, now_s: float) -> ElevatorState:
        """Produce a schema-compliant stateless ElevatorState snapshot."""
        return ElevatorState(
            elevator_id=self.spec.id,
            time_s=now_s,
            floor=self.next_committable_floor(now_s),
            queue=tuple(self.queue),
            persons=self.persons,
            load_kg=round(self.load_kg, 3),
        )

    def assign_passenger(self, passenger: Passenger, now_s: float) -> bool:
        """Assign a passenger to this car and update its stop queue via IQueuePolicy.

        Returns True if the car's active target floor changed while MOVING (requiring DES reschedule).
        """
        self.waiting_assigned.append(passenger)
        f_commit = self.next_committable_floor(now_s)
        old_head = self.queue[0] if self.queue else None

        # If physically full right now, defer src after at least one existing stop
        force_after_first = (not self.can_board(passenger.weight_kg)) and bool(self.queue)

        # While doors are already closing/opening/boarding at a floor, never let an unboardable
        # same-floor stop sit at queue[0]; if it IS boardable, queue[0] == current_floor will
        # trigger a clean DOOR_CLOSING -> DOOR_OPENING re-open.
        self.queue = self.queue_policy.insert(
            start_floor=f_commit,
            queue=self.queue,
            src=passenger.request.src,
            dst=passenger.request.dst,
            force_after_first=force_after_first,
        )

        # Safety: if currently MOVING, ensure queue[0] is still physically committable
        if self.status == CarStatus.MOVING and self.motion_segment is not None and self.queue:
            new_head = self.queue[0]
            if new_head != old_head:
                # Only retarget mid-trip if new_head is in current direction at or beyond f_commit
                # and strictly before the old target
                d = self.motion_segment.direction
                if (d == 1 and f_commit <= new_head < self.motion_segment.target_floor) or (
                    d == -1 and f_commit >= new_head > self.motion_segment.target_floor
                ):
                    return True
                # Otherwise keep current target at head so we never reverse instantaneously mid-flight
                if self.motion_segment.target_floor in self.queue:
                    self.queue.remove(self.motion_segment.target_floor)
                self.queue.insert(0, self.motion_segment.target_floor)
        return False

    def start_moving(self, now_s: float) -> MotionSegment:
        """Transition to MOVING toward queue[0] and return the exact analytical segment."""
        target = self.queue[0]
        pos, vel = self.position_and_velocity(now_s)
        seg = Kinematics.build_segment(
            start_time_s=now_s,
            start_pos=pos,
            start_vel=vel,
            target_floor=target,
            max_speed=self.spec.max_speed_floors_per_s,
            accel=self.spec.acceleration_floors_per_s2,
        )
        self.motion_segment = seg
        self.status = CarStatus.MOVING
        self.event_token += 1
        return seg

    def arrive_at_target(self) -> None:
        """Complete the current motion segment at target_floor."""
        if self.motion_segment is not None:
            self.current_floor = self.motion_segment.target_floor
            self.motion_segment = None
        self.total_stops += 1

    def perform_boarding(
        self, now_s: float, rng: random.Random
    ) -> tuple[list[OutputCsvRow], float]:
        """Execute alighting (DROPOFF) then capacity-checked boarding (PICKUP) at current_floor.

        Returns (emitted OutputCsvRows, total sampled boarding_duration_s).
        """
        events: list[OutputCsvRow] = []
        transfer_count = 0

        # 1. Alight passengers whose dst == current_floor first (frees capacity)
        remaining_onboard: list[Passenger] = []
        for pax in self.onboard:
            if pax.request.dst == self.current_floor:
                pax.status = PassengerStatus.COMPLETED
                pax.dropoff_time_s = now_s
                transfer_count += 1
                events.append(
                    OutputCsvRow(
                        request_id=pax.request.request_id,
                        time_s=now_s,
                        src=pax.request.src,
                        dst=pax.request.dst,
                        elevator_id=self.spec.id,
                        event=OutputEvent.DROPOFF,
                        floor=self.current_floor,
                    )
                )
            else:
                remaining_onboard.append(pax)
        self.onboard = remaining_onboard

        # 2. Board waiting passengers at current_floor in FIFO order while capacity allows
        remaining_waiting: list[Passenger] = []
        blocked_here: list[Passenger] = []
        for pax in self.waiting_assigned:
            if pax.request.src == self.current_floor:
                if self.can_board(pax.weight_kg):
                    pax.status = PassengerStatus.ONBOARD
                    pax.pickup_time_s = now_s
                    self.onboard.append(pax)
                    transfer_count += 1
                    events.append(
                        OutputCsvRow(
                            request_id=pax.request.request_id,
                            time_s=now_s,
                            src=pax.request.src,
                            dst=pax.request.dst,
                            elevator_id=self.spec.id,
                            event=OutputEvent.PICKUP,
                            floor=self.current_floor,
                        )
                    )
                    # Ensure passenger's dst is in queue
                    if pax.request.dst not in self.queue:
                        self.queue = self.queue_policy.insert(
                            start_floor=self.current_floor,
                            queue=self.queue,
                            src=self.current_floor,
                            dst=pax.request.dst,
                            force_after_first=False,
                        )
                else:
                    remaining_waiting.append(pax)
                    blocked_here.append(pax)
            else:
                remaining_waiting.append(pax)
        self.waiting_assigned = remaining_waiting

        # 3. Remove current_floor from head of queue
        while self.queue and self.queue[0] == self.current_floor:
            self.queue.pop(0)

        # 4. Ensure all onboard destinations and remaining waiting sources remain scheduled
        for pax in self.onboard:
            if pax.request.dst not in self.queue:
                self.queue.append(pax.request.dst)

        # 5. Full-car loop prevention: if passengers were blocked here, defer current_floor
        #    AFTER the next dropoff stop so the car departs, unloads, and returns.
        if blocked_here:
            # Remove any stale occurrence of current_floor at head
            while self.queue and self.queue[0] == self.current_floor:
                self.queue.pop(0)
            for pax in blocked_here:
                self.queue = self.queue_policy.insert(
                    start_floor=self.current_floor,
                    queue=self.queue,
                    src=pax.request.src,
                    dst=pax.request.dst,
                    force_after_first=bool(self.queue),
                )

        # Sample stochastic boarding/alighting duration
        dwell_s = sum(self.spec.boarding_time_s.sample(rng) for _ in range(transfer_count))
        return events, dwell_s
