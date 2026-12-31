"""Discrete-Event Simulation (DES) engine with exact analytical kinematics."""

from __future__ import annotations

import heapq
import random
from dataclasses import dataclass
from enum import IntEnum
from typing import TYPE_CHECKING, Callable

from src.analytics.metrics import MetricsCalculator, SimulationMetrics
from src.models.contract import (
    OutputCsvRow,
    OutputEvent,
    Request,
    SimulationConfig,
)
from src.simulator.elevator_car import CarStatus, ElevatorCar, Passenger

if TYPE_CHECKING:
    from src.allocators.base import IAllocator


class _EventPriority(IntEnum):
    """Deterministic tie-breaking priority for simultaneous DES events."""

    CAR_ARRIVAL = 1
    DOOR_OPENED = 2
    BOARDING_DONE = 3
    DOOR_CLOSED = 4
    REQUEST_ARRIVAL = 5
    FRAME_SAMPLE = 6


@dataclass(frozen=True)
class CarFrame:
    """Visual state snapshot of a single elevator car for GUI streaming."""

    elevator_id: str
    position: float
    velocity: float
    status: str
    persons: int
    max_persons: int
    load_kg: float
    max_weight_kg: float
    queue: tuple[int, ...]


@dataclass(frozen=True)
class FrameSnapshot:
    """Full building frame snapshot emitted at sample_dt_s intervals."""

    time_s: float
    cars: tuple[CarFrame, ...]
    waiting_by_floor: dict[int, list[str]]  # floor -> list of assigned elevator_ids
    completed_count: int
    total_requests: int
    waiting_details_by_floor: dict[int, list[tuple[str, int]]] = None  # floor -> [(eid, dst), ...]
    live_avg_ttd_s: float = 0.0
    live_avg_wait_s: float = 0.0
    live_p95_wait_s: float = 0.0
    live_stops_per_pax: float = 0.0
    live_total_stops: int = 0


@dataclass(frozen=True)
class SimulationResult:
    """Complete result of a SimulationEngine.run() execution."""

    output_rows: list[OutputCsvRow]
    metrics: SimulationMetrics
    elapsed_sim_s: float
    total_stops: int
    fallback_count: int = 0


class SimulationEngine:
    """Priority-queue DES engine driving ElevatorCars and a stateless IAllocator."""

    def __init__(
        self,
        config: SimulationConfig,
        allocator: IAllocator,
        nominal_weight_kg: float = 75.0,
    ) -> None:
        self.config = config
        self.allocator = allocator
        self.nominal_weight_kg = float(nominal_weight_kg)

    def run(
        self,
        requests: list[Request],
        sample_dt_s: float | None = None,
        on_frame: Callable[[FrameSnapshot], None] | None = None,
        state_observer: Callable[[list[ElevatorCar], float], None] | None = None,
    ) -> SimulationResult:
        """Execute the full simulation until all requests reach DROPOFF."""
        # Separate RNG stream from RequestGenerator (seed + 10007)
        sim_rng = random.Random(self.config.seed + 10007)
        queue_policy = self.allocator.queue_policy()

        cars: dict[str, ElevatorCar] = {
            spec.id: ElevatorCar(spec=spec, queue_policy=queue_policy)
            for spec in self.config.building.elevators
        }
        car_list = list(cars.values())

        # Heap entries: (event_time_s, priority, seq_id, payload)
        heap: list[tuple[float, int, int, tuple]] = []
        seq = 0

        def push(t: float, prio: _EventPriority, payload: tuple) -> None:
            nonlocal seq
            heapq.heappush(heap, (t, int(prio), seq, payload))
            seq += 1

        for req in requests:
            push(req.time_s, _EventPriority.REQUEST_ARRIVAL, ("REQ", req))

        output_rows: list[OutputCsvRow] = []
        completed_count = 0
        total_requests = len(requests)
        last_event_time = 0.0
        next_sample_time = 0.0 if (sample_dt_s and on_frame) else None

        # Incremental live-metrics trackers (populated only when on_frame is active)
        track_live = on_frame is not None
        assign_times: dict[str, float] = {}
        pickup_times: dict[str, float] = {}
        car_stop_times: dict[str, list[float]] = {eid: [] for eid in cars}
        car_stop_keys: set[tuple[str, int, float]] = set()
        live_ttds: list[float] = []
        live_waits: list[float] = []
        live_inter_stops: list[int] = []

        def schedule_car_departure_or_open(car: ElevatorCar, now_s: float) -> None:
            if not car.queue:
                car.status = CarStatus.IDLE
                car.motion_segment = None
                return
            next_stop = car.queue[0]
            if next_stop == car.current_floor:
                if car.has_servable_passenger_at(car.current_floor):
                    car.status = CarStatus.DOOR_OPENING
                    car.event_token += 1
                    push(
                        now_s + car.spec.door_open_s,
                        _EventPriority.DOOR_OPENED,
                        ("DOOR_OPENED", car.spec.id, car.event_token),
                    )
                    return
                # Drop redundant same-floor stop with nothing servable
                car.queue.pop(0)
                schedule_car_departure_or_open(car, now_s)
                return

            seg = car.start_moving(now_s)
            push(
                seg.arrival_time_s,
                _EventPriority.CAR_ARRIVAL,
                ("CAR_ARRIVAL", car.spec.id, car.event_token),
            )

        def emit_frame(t: float) -> None:
            if on_frame is None:
                return
            car_frames = []
            waiting_by_floor: dict[int, list[str]] = {}
            waiting_details: dict[int, list[tuple[str, int]]] = {}
            for c in car_list:
                pos, vel = c.position_and_velocity(t)
                car_frames.append(
                    CarFrame(
                        elevator_id=c.spec.id,
                        position=pos,
                        velocity=vel,
                        status=c.status.value,
                        persons=c.persons,
                        max_persons=c.spec.max_persons,
                        load_kg=c.load_kg,
                        max_weight_kg=c.spec.max_weight_kg,
                        queue=tuple(c.queue),
                    )
                )
                for p in c.waiting_assigned:
                    waiting_by_floor.setdefault(p.request.src, []).append(c.spec.id)
                    waiting_details.setdefault(p.request.src, []).append(
                        (c.spec.id, p.request.dst)
                    )

            n_done = len(live_ttds)
            if n_done > 0:
                avg_ttd = sum(live_ttds) / n_done
                avg_wt = sum(live_waits) / n_done
                p95_wt = MetricsCalculator._percentile(sorted(live_waits), 0.95)
                avg_sp = sum(live_inter_stops) / n_done
            else:
                avg_ttd = avg_wt = p95_wt = avg_sp = 0.0

            on_frame(
                FrameSnapshot(
                    time_s=t,
                    cars=tuple(car_frames),
                    waiting_by_floor=waiting_by_floor,
                    waiting_details_by_floor=waiting_details,
                    completed_count=completed_count,
                    total_requests=total_requests,
                    live_avg_ttd_s=avg_ttd,
                    live_avg_wait_s=avg_wt,
                    live_p95_wait_s=p95_wt,
                    live_stops_per_pax=avg_sp,
                    live_total_stops=sum(c.total_stops for c in car_list),
                )
            )

        self.allocator.initialize(self.config)
        try:
            while heap:
                event_t, _, _, payload = heapq.heappop(heap)

                # Emit periodic GUI frames up to event_t
                if next_sample_time is not None and sample_dt_s is not None:
                    while next_sample_time <= event_t:
                        emit_frame(next_sample_time)
                        next_sample_time += sample_dt_s

                last_event_time = event_t
                kind = payload[0]

                if kind == "REQ":
                    req: Request = payload[1]
                    states = [c.to_state(event_t) for c in car_list]
                    resp = self.allocator.allocate(req, states)
                    if resp.request_id != req.request_id:
                        raise RuntimeError(
                            f"Allocator response request_id mismatch: expected {req.request_id}, got {resp.request_id}"
                        )
                    if resp.elevator_id not in cars:
                        raise RuntimeError(f"Allocator returned unknown elevator_id: '{resp.elevator_id}'")
                    car = cars[resp.elevator_id]
                    if not car.spec.serves(req.src, req.dst):
                        raise RuntimeError(
                            f"Allocator assigned ineligible car '{car.spec.id}' for {req.src} -> {req.dst}"
                        )

                    pax = Passenger(
                        request=req,
                        elevator_id=car.spec.id,
                        weight_kg=self.nominal_weight_kg,
                    )
                    retargeted = car.assign_passenger(pax, event_t)
                    output_rows.append(
                        OutputCsvRow(
                            request_id=req.request_id,
                            time_s=event_t,
                            src=req.src,
                            dst=req.dst,
                            elevator_id=car.spec.id,
                            event=OutputEvent.ASSIGN,
                            floor=req.src,
                        )
                    )
                    if track_live:
                        assign_times[req.request_id] = event_t
                    if car.status == CarStatus.IDLE:
                        schedule_car_departure_or_open(car, event_t)
                    elif retargeted and car.status == CarStatus.MOVING:
                        seg = car.start_moving(event_t)
                        push(
                            seg.arrival_time_s,
                            _EventPriority.CAR_ARRIVAL,
                            ("CAR_ARRIVAL", car.spec.id, car.event_token),
                        )

                elif kind == "CAR_ARRIVAL":
                    _, eid, token = payload
                    car = cars[eid]
                    if token != car.event_token or car.status != CarStatus.MOVING:
                        continue
                    car.arrive_at_target()
                    car.status = CarStatus.DOOR_OPENING
                    car.event_token += 1
                    push(
                        event_t + car.spec.door_open_s,
                        _EventPriority.DOOR_OPENED,
                        ("DOOR_OPENED", eid, car.event_token),
                    )

                elif kind == "DOOR_OPENED":
                    _, eid, token = payload
                    car = cars[eid]
                    if token != car.event_token or car.status != CarStatus.DOOR_OPENING:
                        continue
                    car.status = CarStatus.BOARDING
                    events, dwell_s = car.perform_boarding(event_t, sim_rng)
                    output_rows.extend(events)
                    if track_live and events:
                        stop_key = (eid, car.current_floor, round(event_t, 3))
                        if stop_key not in car_stop_keys:
                            car_stop_keys.add(stop_key)
                            car_stop_times[eid].append(event_t)
                        for ev in events:
                            if ev.event == OutputEvent.PICKUP:
                                pickup_times[ev.request_id] = ev.time_s
                            elif ev.event == OutputEvent.DROPOFF:
                                t_a = assign_times[ev.request_id]
                                t_p = pickup_times[ev.request_id]
                                live_ttds.append(ev.time_s - t_a)
                                live_waits.append(t_p - t_a)
                                stops = car_stop_times[eid]
                                inter = sum(1 for st in stops if t_p + 1e-6 < st < ev.time_s - 1e-6)
                                live_inter_stops.append(inter)
                    completed_count += sum(1 for e in events if e.event == OutputEvent.DROPOFF)
                    car.event_token += 1
                    push(
                        event_t + dwell_s,
                        _EventPriority.BOARDING_DONE,
                        ("BOARDING_DONE", eid, car.event_token),
                    )

                elif kind == "BOARDING_DONE":
                    _, eid, token = payload
                    car = cars[eid]
                    if token != car.event_token or car.status != CarStatus.BOARDING:
                        continue
                    car.status = CarStatus.DOOR_CLOSING
                    car.event_token += 1
                    push(
                        event_t + car.spec.door_close_s,
                        _EventPriority.DOOR_CLOSED,
                        ("DOOR_CLOSED", eid, car.event_token),
                    )

                elif kind == "DOOR_CLOSED":
                    _, eid, token = payload
                    car = cars[eid]
                    if token != car.event_token or car.status != CarStatus.DOOR_CLOSING:
                        continue
                    schedule_car_departure_or_open(car, event_t)

                if state_observer is not None:
                    state_observer(car_list, event_t)

            if on_frame is not None:
                emit_frame(last_event_time)

            metrics = MetricsCalculator.compute(output_rows)
            fallback_count = getattr(self.allocator, "fallback_count", 0)
            return SimulationResult(
                output_rows=output_rows,
                metrics=metrics,
                elapsed_sim_s=last_event_time,
                total_stops=sum(c.total_stops for c in car_list),
                fallback_count=fallback_count,
            )
        finally:
            self.allocator.close()
