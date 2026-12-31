"""Schema-aligned immutable domain models for the Smart Elevator DDS."""

from __future__ import annotations

import bisect
import random
from dataclasses import dataclass
from enum import Enum
from typing import Any


class OutputEvent(str, Enum):
    """Lifecycle event types for OutputCsvRow."""

    ASSIGN = "ASSIGN"
    PICKUP = "PICKUP"
    DROPOFF = "DROPOFF"


@dataclass(frozen=True)
class FloorSet:
    """Represents a set of discrete floors (either contiguous range or explicit list)."""

    floors: frozenset[int]
    sorted_floors: tuple[int, ...]
    is_range: bool = False

    @classmethod
    def from_json(cls, raw: dict[str, int] | list[int]) -> FloorSet:
        if isinstance(raw, dict):
            if set(raw.keys()) != {"min", "max"}:
                raise ValueError(f"Range FloorSet must have keys {{'min', 'max'}}, got {set(raw.keys())}")
            min_f, max_f = raw["min"], raw["max"]
            if not (isinstance(min_f, int) and not isinstance(min_f, bool)) or not (
                isinstance(max_f, int) and not isinstance(max_f, bool)
            ):
                raise ValueError("FloorSet min/max must be integers")
            if min_f > max_f:
                raise ValueError(f"FloorSet min ({min_f}) cannot exceed max ({max_f})")
            ordered = tuple(range(min_f, max_f + 1))
            return cls(floors=frozenset(ordered), sorted_floors=ordered, is_range=True)

        if isinstance(raw, list):
            if not raw:
                raise ValueError("FloorSet list must contain at least one floor")
            if any(not isinstance(x, int) or isinstance(x, bool) for x in raw):
                raise ValueError("FloorSet list items must be integers")
            if len(set(raw)) != len(raw):
                raise ValueError("FloorSet list items must be unique")
            ordered = tuple(sorted(raw))
            return cls(floors=frozenset(ordered), sorted_floors=ordered, is_range=False)

        raise TypeError(f"Unsupported FloorSet representation: {type(raw).__name__}")

    def to_json(self) -> dict[str, int] | list[int]:
        if self.is_range:
            return {"min": self.sorted_floors[0], "max": self.sorted_floors[-1]}
        return list(self.sorted_floors)

    def contains(self, floor: int) -> bool:
        return floor in self.floors

    def __contains__(self, floor: object) -> bool:
        return floor in self.floors

    def __len__(self) -> int:
        return len(self.sorted_floors)

    def min_floor(self) -> int:
        return self.sorted_floors[0]

    def max_floor(self) -> int:
        return self.sorted_floors[-1]

    def nearest_in_direction(
        self, pos: float, direction: int, bound_floor: int | None = None
    ) -> int:
        """Return the nearest valid floor from pos in the given direction (+1, -1, 0)."""
        sf = self.sorted_floors
        eps = 1e-9
        if direction > 0:
            idx = bisect.bisect_left(sf, pos - eps)
            candidate = sf[idx] if idx < len(sf) else sf[-1]
            if bound_floor is not None and candidate > bound_floor:
                return bound_floor
            return candidate
        if direction < 0:
            idx = bisect.bisect_right(sf, pos + eps) - 1
            candidate = sf[idx] if idx >= 0 else sf[0]
            if bound_floor is not None and candidate < bound_floor:
                return bound_floor
            return candidate
        return min(sf, key=lambda f: (abs(f - pos), f))


@dataclass(frozen=True)
class BoardingTimeSpec:
    """Truncated-normal passenger boarding/alighting time distribution."""

    mean: float
    std: float
    min: float

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BoardingTimeSpec:
        return cls(
            mean=float(data["mean"]),
            std=float(data["std"]),
            min=float(data["min"]),
        )

    def to_dict(self) -> dict[str, float]:
        return {"mean": self.mean, "std": self.std, "min": self.min}

    def sample(self, rng: random.Random) -> float:
        if self.std == 0.0:
            return max(self.min, self.mean)
        return max(self.min, rng.gauss(self.mean, self.std))


@dataclass(frozen=True)
class ElevatorSpec:
    """Static physical specification of an elevator car."""

    id: str
    floors: FloorSet
    initial_floor: int
    max_weight_kg: float
    max_persons: int
    door_open_s: float
    door_close_s: float
    max_speed_floors_per_s: float
    acceleration_floors_per_s2: float
    boarding_time_s: BoardingTimeSpec

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ElevatorSpec:
        return cls(
            id=str(data["id"]),
            floors=FloorSet.from_json(data["floors"]),
            initial_floor=int(data["initial_floor"]),
            max_weight_kg=float(data["max_weight_kg"]),
            max_persons=int(data["max_persons"]),
            door_open_s=float(data["door_open_s"]),
            door_close_s=float(data["door_close_s"]),
            max_speed_floors_per_s=float(data["max_speed_floors_per_s"]),
            acceleration_floors_per_s2=float(data["acceleration_floors_per_s2"]),
            boarding_time_s=BoardingTimeSpec.from_dict(data["boarding_time_s"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "floors": self.floors.to_json(),
            "initial_floor": self.initial_floor,
            "max_weight_kg": self.max_weight_kg,
            "max_persons": self.max_persons,
            "door_open_s": self.door_open_s,
            "door_close_s": self.door_close_s,
            "max_speed_floors_per_s": self.max_speed_floors_per_s,
            "acceleration_floors_per_s2": self.acceleration_floors_per_s2,
            "boarding_time_s": self.boarding_time_s.to_dict(),
        }

    def serves(self, src: int, dst: int) -> bool:
        return self.floors.contains(src) and self.floors.contains(dst)


@dataclass(frozen=True)
class BuildingMetadata:
    """Optional descriptive metadata for a building."""

    building_type: str | None = None
    lobby_floor: int | None = None
    occupants: int | None = None
    timezone: str | None = None
    notes: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BuildingMetadata:
        return cls(
            building_type=data.get("building_type"),
            lobby_floor=data.get("lobby_floor"),
            occupants=data.get("occupants"),
            timezone=data.get("timezone"),
            notes=data.get("notes"),
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.building_type is not None:
            out["building_type"] = self.building_type
        if self.lobby_floor is not None:
            out["lobby_floor"] = self.lobby_floor
        if self.occupants is not None:
            out["occupants"] = self.occupants
        if self.timezone is not None:
            out["timezone"] = self.timezone
        if self.notes is not None:
            out["notes"] = self.notes
        return out


@dataclass(frozen=True)
class BuildingSpec:
    """Building specification containing floor set and elevator fleet."""

    name: str
    floors: FloorSet
    elevators: tuple[ElevatorSpec, ...]
    address: str | None = None
    metadata: BuildingMetadata | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BuildingSpec:
        meta = BuildingMetadata.from_dict(data["metadata"]) if "metadata" in data else None
        return cls(
            name=str(data["name"]),
            floors=FloorSet.from_json(data["floors"]),
            elevators=tuple(ElevatorSpec.from_dict(e) for e in data["elevators"]),
            address=data.get("address"),
            metadata=meta,
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": self.name,
            "floors": self.floors.to_json(),
            "elevators": [e.to_dict() for e in self.elevators],
        }
        if self.address is not None:
            out["address"] = self.address
        if self.metadata is not None:
            out["metadata"] = self.metadata.to_dict()
        return out

    def lobby_floor(self) -> int:
        if self.metadata is not None and self.metadata.lobby_floor is not None:
            return self.metadata.lobby_floor
        if self.floors.contains(0):
            return 0
        return self.floors.min_floor()

    def eligible_elevators(self, src: int, dst: int) -> list[ElevatorSpec]:
        return [e for e in self.elevators if e.serves(src, dst)]


@dataclass(frozen=True)
class SimulationConfig:
    """Root simulation configuration matching #/$defs/SimulationConfig."""

    seed: int
    building: BuildingSpec

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SimulationConfig:
        return cls(
            seed=int(data["seed"]),
            building=BuildingSpec.from_dict(data["building"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "seed": self.seed,
            "building": self.building.to_dict(),
        }


@dataclass(frozen=True)
class Request:
    """Passenger destination-dispatch request matching #/$defs/Request."""

    request_id: str
    time_s: float
    src: int
    dst: int

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Request:
        return cls(
            request_id=str(data["request_id"]),
            time_s=float(data["time_s"]),
            src=int(data["src"]),
            dst=int(data["dst"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "time_s": self.time_s,
            "src": self.src,
            "dst": self.dst,
        }


@dataclass(frozen=True)
class ElevatorState:
    """Point-in-time stateless snapshot matching #/$defs/ElevatorState."""

    elevator_id: str
    time_s: float
    floor: int
    queue: tuple[int, ...]
    persons: int | None = None
    load_kg: float | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ElevatorState:
        return cls(
            elevator_id=str(data["elevator_id"]),
            time_s=float(data["time_s"]),
            floor=int(data["floor"]),
            queue=tuple(int(f) for f in data["queue"]),
            persons=int(data["persons"]) if "persons" in data else None,
            load_kg=float(data["load_kg"]) if "load_kg" in data else None,
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "elevator_id": self.elevator_id,
            "time_s": self.time_s,
            "floor": self.floor,
            "queue": list(self.queue),
        }
        if self.persons is not None:
            out["persons"] = self.persons
        if self.load_kg is not None:
            out["load_kg"] = self.load_kg
        return out


@dataclass(frozen=True)
class Response:
    """Allocation decision matching #/$defs/Response."""

    request_id: str
    elevator_id: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Response:
        return cls(
            request_id=str(data["request_id"]),
            elevator_id=str(data["elevator_id"]),
        )

    def to_dict(self) -> dict[str, str]:
        return {
            "request_id": self.request_id,
            "elevator_id": self.elevator_id,
        }


@dataclass(frozen=True)
class OutputCsvRow:
    """Simulation lifecycle log row matching #/$defs/OutputCsvRow."""

    request_id: str
    time_s: float
    src: int
    dst: int
    elevator_id: str
    event: OutputEvent
    floor: int

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> OutputCsvRow:
        return cls(
            request_id=str(data["request_id"]),
            time_s=float(data["time_s"]),
            src=int(data["src"]),
            dst=int(data["dst"]),
            elevator_id=str(data["elevator_id"]),
            event=OutputEvent(str(data["event"])),
            floor=int(data["floor"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "time_s": self.time_s,
            "src": self.src,
            "dst": self.dst,
            "elevator_id": self.elevator_id,
            "event": self.event.value,
            "floor": self.floor,
        }
