"""Draft 2020-12 JSON Schema contract validator + semantic integrity checks."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, ValidationError

from src.models.contract import BuildingSpec, FloorSet

DEFAULT_SCHEMA_PATH = (
    Path(__file__).resolve().parents[2] / "schemas" / "shared_class_contract.schema.json"
)


class ContractValidationError(ValueError):
    """Raised when an object violates the JSON schema or semantic contract."""


class ContractValidator:
    """Validates system payloads against schemas/shared_class_contract.schema.json."""

    def __init__(self, schema_path: Path = DEFAULT_SCHEMA_PATH) -> None:
        self.schema_path = Path(schema_path)
        with self.schema_path.open("r", encoding="utf-8") as fh:
            self._schema: dict[str, Any] = json.load(fh)
        Draft202012Validator.check_schema(self._schema)
        self._validators: dict[str, Draft202012Validator] = {}

    def _get_validator(self, def_name: str) -> Draft202012Validator:
        if def_name not in self._validators:
            sub_schema = {
                "$schema": self._schema["$schema"],
                "$defs": self._schema["$defs"],
                "$ref": f"#/$defs/{def_name}",
            }
            self._validators[def_name] = Draft202012Validator(sub_schema)
        return self._validators[def_name]

    def _validate_def(self, def_name: str, data: dict[str, Any]) -> None:
        validator = self._get_validator(def_name)
        try:
            validator.validate(data)
        except ValidationError as exc:
            path = ".".join(str(p) for p in exc.absolute_path) or "<root>"
            raise ContractValidationError(
                f"{def_name} validation failed at '{path}': {exc.message}"
            ) from exc

    def validate_simulation_config(self, data: dict[str, Any]) -> None:
        """Validate SimulationConfig against schema and semantic building invariants."""
        self._validate_def("SimulationConfig", data)

        building_raw = data["building"]
        try:
            building_floors = FloorSet.from_json(building_raw["floors"])
        except ValueError as exc:
            raise ContractValidationError(f"Invalid building.floors: {exc}") from exc

        meta = building_raw.get("metadata")
        if meta and "lobby_floor" in meta:
            if not building_floors.contains(meta["lobby_floor"]):
                raise ContractValidationError(
                    f"metadata.lobby_floor ({meta['lobby_floor']}) is not in building.floors"
                )

        seen_ids: set[str] = set()
        for elev in building_raw["elevators"]:
            eid = elev["id"]
            if eid in seen_ids:
                raise ContractValidationError(f"Duplicate elevator id: '{eid}'")
            seen_ids.add(eid)

            try:
                elev_floors = FloorSet.from_json(elev["floors"])
            except ValueError as exc:
                raise ContractValidationError(f"Invalid floors for elevator '{eid}': {exc}") from exc

            if not elev_floors.floors.issubset(building_floors.floors):
                extra = sorted(elev_floors.floors - building_floors.floors)
                raise ContractValidationError(
                    f"Elevator '{eid}' serves floors outside building.floors: {extra}"
                )

            if not elev_floors.contains(elev["initial_floor"]):
                raise ContractValidationError(
                    f"Elevator '{eid}' initial_floor ({elev['initial_floor']}) is not in its served floors"
                )

            bt = elev["boarding_time_s"]
            if bt["min"] > bt["mean"]:
                raise ContractValidationError(
                    f"Elevator '{eid}' boarding_time_s.min ({bt['min']}) exceeds mean ({bt['mean']})"
                )

    def validate_request(
        self, data: dict[str, Any], building: BuildingSpec | None = None
    ) -> None:
        self._validate_def("Request", data)
        if data["src"] == data["dst"]:
            raise ContractValidationError(
                f"Request '{data['request_id']}' has identical src and dst ({data['src']})"
            )
        if building is not None:
            if not building.floors.contains(data["src"]) or not building.floors.contains(data["dst"]):
                raise ContractValidationError(
                    f"Request '{data['request_id']}' references floors outside building '{building.name}'"
                )
            if not building.eligible_elevators(data["src"], data["dst"]):
                raise ContractValidationError(
                    f"Request '{data['request_id']}' ({data['src']} -> {data['dst']}) has no eligible elevator"
                )

    def validate_elevator_state(self, data: dict[str, Any]) -> None:
        self._validate_def("ElevatorState", data)

    def validate_response(self, data: dict[str, Any]) -> None:
        self._validate_def("Response", data)

    def validate_output_row(self, data: dict[str, Any]) -> None:
        self._validate_def("OutputCsvRow", data)
