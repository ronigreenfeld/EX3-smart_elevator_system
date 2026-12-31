"""Exact analytical kinematics (triangular/trapezoidal profiles) and commit-point math."""

from __future__ import annotations

import math
from dataclasses import dataclass

from src.models.contract import FloorSet


@dataclass(frozen=True)
class MotionSegment:
    """Analytical kinematic profile for a single travel leg from start_pos to target_floor."""

    start_time_s: float
    start_pos: float
    start_vel: float
    target_floor: int
    direction: int  # +1 or -1
    accel: float
    v_peak: float
    t_accel: float
    t_cruise: float
    t_decel: float

    @property
    def duration_s(self) -> float:
        return self.t_accel + self.t_cruise + self.t_decel

    @property
    def arrival_time_s(self) -> float:
        return self.start_time_s + self.duration_s

    def position_and_velocity(self, now_s: float) -> tuple[float, float]:
        """Return exact analytical (position, signed_velocity) at time now_s."""
        dt = now_s - self.start_time_s
        if dt <= 0.0:
            return self.start_pos, self.start_vel
        total = self.duration_s
        if dt >= total:
            return float(self.target_floor), 0.0

        d = float(self.direction)
        v0 = abs(self.start_vel)
        a = self.accel

        if dt <= self.t_accel:
            dist = v0 * dt + 0.5 * a * dt * dt
            vel = v0 + a * dt
        elif dt <= self.t_accel + self.t_cruise:
            dt_c = dt - self.t_accel
            dist_a = v0 * self.t_accel + 0.5 * a * self.t_accel * self.t_accel
            dist = dist_a + self.v_peak * dt_c
            vel = self.v_peak
        else:
            dt_rem = total - dt
            dist_rem = 0.5 * a * dt_rem * dt_rem
            pos = float(self.target_floor) - d * dist_rem
            vel = a * dt_rem
            return pos, d * vel

        return self.start_pos + d * dist, d * vel


class Kinematics:
    """Stateless analytical kinematics utilities."""

    @staticmethod
    def travel_time(delta_floors: float, max_speed: float, accel: float) -> float:
        """Exact rest-to-rest travel time for a distance of delta_floors."""
        dist = abs(delta_floors)
        if dist <= 0.0:
            return 0.0
        d_crit = (max_speed * max_speed) / accel
        if dist < d_crit:
            return 2.0 * math.sqrt(dist / accel)
        return (dist / max_speed) + (max_speed / accel)

    @staticmethod
    def braking_distance(velocity: float, accel: float) -> float:
        """Minimum distance required to decelerate from velocity to rest."""
        return (velocity * velocity) / (2.0 * accel)

    @staticmethod
    def build_segment(
        start_time_s: float,
        start_pos: float,
        start_vel: float,
        target_floor: int,
        max_speed: float,
        accel: float,
    ) -> MotionSegment:
        """Build an exact analytical motion segment from (start_pos, start_vel) to target_floor."""
        delta = float(target_floor) - start_pos
        if abs(delta) <= 1e-9:
            return MotionSegment(
                start_time_s=start_time_s,
                start_pos=float(target_floor),
                start_vel=0.0,
                target_floor=target_floor,
                direction=1,
                accel=accel,
                v_peak=0.0,
                t_accel=0.0,
                t_cruise=0.0,
                t_decel=0.0,
            )

        direction = 1 if delta > 0.0 else -1
        dist = abs(delta)

        # Signed speed in the direction of travel (clamped >= 0 for valid commit-point retargets)
        v0 = max(0.0, start_vel * direction)
        v0 = min(v0, max_speed)

        # If braking distance from v0 slightly exceeds dist due to float eps, decelerate directly
        d_brake = (v0 * v0) / (2.0 * accel)
        if d_brake >= dist - 1e-9:
            eff_accel = (v0 * v0) / (2.0 * dist) if v0 > 0.0 else accel
            t_decel = v0 / eff_accel if eff_accel > 0.0 else 0.0
            return MotionSegment(
                start_time_s=start_time_s,
                start_pos=start_pos,
                start_vel=direction * v0,
                target_floor=target_floor,
                direction=direction,
                accel=eff_accel,
                v_peak=v0,
                t_accel=0.0,
                t_cruise=0.0,
                t_decel=t_decel,
            )

        # Distance required to accelerate from v0 to max_speed and decelerate to 0
        d_trap = (2.0 * max_speed * max_speed - v0 * v0) / (2.0 * accel)
        if dist >= d_trap:
            v_peak = max_speed
            t_accel = (v_peak - v0) / accel
            t_decel = v_peak / accel
            t_cruise = (dist - d_trap) / max_speed
        else:
            v_peak = math.sqrt(accel * dist + 0.5 * v0 * v0)
            v_peak = max(v_peak, v0)
            t_accel = (v_peak - v0) / accel
            t_cruise = 0.0
            t_decel = v_peak / accel

        return MotionSegment(
            start_time_s=start_time_s,
            start_pos=start_pos,
            start_vel=direction * v0,
            target_floor=target_floor,
            direction=direction,
            accel=accel,
            v_peak=v_peak,
            t_accel=t_accel,
            t_cruise=t_cruise,
            t_decel=t_decel,
        )

    @staticmethod
    def position_and_velocity(
        start_floor: int,
        target_floor: int,
        elapsed_s: float,
        max_speed: float,
        accel: float,
    ) -> tuple[float, float]:
        """Convenience rest-to-rest position & velocity query."""
        seg = Kinematics.build_segment(0.0, float(start_floor), 0.0, target_floor, max_speed, accel)
        return seg.position_and_velocity(elapsed_s)

    @staticmethod
    def next_committable_floor(
        pos: float,
        velocity: float,
        accel: float,
        floor_set: FloorSet,
        target_floor: int | None = None,
    ) -> int:
        """Compute the nearest valid integer floor where the car can physically stop."""
        if abs(velocity) <= 1e-9:
            return floor_set.nearest_in_direction(pos, 0)

        d_brake = Kinematics.braking_distance(velocity, accel)
        if velocity > 0.0:
            stop_pos = pos + d_brake
            return floor_set.nearest_in_direction(stop_pos, +1, bound_floor=target_floor)
        stop_pos = pos - d_brake
        return floor_set.nearest_in_direction(stop_pos, -1, bound_floor=target_floor)
