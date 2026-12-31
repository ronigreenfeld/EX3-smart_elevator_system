"""Contract validation tests against schemas/shared_class_contract.schema.json."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.io import (
    ConfigLoader,
    ContractValidationError,
    ContractValidator,
    OutputCsvWriter,
    RequestsCsvIO,
)
from src.models import ElevatorState, OutputCsvRow, OutputEvent, Request, Response

CONFIGS_DIR = Path(__file__).resolve().parents[1] / "configs"


@pytest.fixture(scope="module")
def validator() -> ContractValidator:
    return ContractValidator()


@pytest.mark.parametrize(
    "config_path",
    sorted(CONFIGS_DIR.glob("*.json")),
    ids=lambda p: p.name,
)
def test_all_sample_configs_are_schema_valid(config_path: Path, validator: ContractValidator) -> None:
    config = ConfigLoader.load(config_path, validate=True, validator=validator)
    # Round-trip to_dict() must also pass strict schema validation
    validator.validate_simulation_config(config.to_dict())


def test_rejects_extra_root_property(validator: ContractValidator) -> None:
    with (CONFIGS_DIR / "office_20f_4e.json").open("r", encoding="utf-8") as fh:
        raw = json.load(fh)
    raw["extra_forbidden_key"] = True
    with pytest.raises(ContractValidationError):
        validator.validate_simulation_config(raw)


def test_rejects_elevator_floor_outside_building(validator: ContractValidator) -> None:
    with (CONFIGS_DIR / "office_20f_4e.json").open("r", encoding="utf-8") as fh:
        raw = json.load(fh)
    raw["building"]["elevators"][0]["floors"] = {"min": 0, "max": 25}
    with pytest.raises(ContractValidationError, match="outside building.floors"):
        validator.validate_simulation_config(raw)


def test_rejects_initial_floor_outside_elevator_floors(validator: ContractValidator) -> None:
    with (CONFIGS_DIR / "express_tower_20f_4e.json").open("r", encoding="utf-8") as fh:
        raw = json.load(fh)
    # X1 serves [0, 11..20], not floor 5
    raw["building"]["elevators"][2]["initial_floor"] = 5
    with pytest.raises(ContractValidationError, match="initial_floor"):
        validator.validate_simulation_config(raw)


def test_rejects_duplicate_elevator_ids(validator: ContractValidator) -> None:
    with (CONFIGS_DIR / "office_20f_4e.json").open("r", encoding="utf-8") as fh:
        raw = json.load(fh)
    raw["building"]["elevators"][1]["id"] = raw["building"]["elevators"][0]["id"]
    with pytest.raises(ContractValidationError, match="Duplicate elevator id"):
        validator.validate_simulation_config(raw)


def test_validates_request_state_response_and_output_row(validator: ContractValidator) -> None:
    req = Request(request_id="R0001", time_s=1.25, src=0, dst=10)
    state = ElevatorState(
        elevator_id="E1", time_s=1.25, floor=3, queue=(5, 10), persons=2, load_kg=150.0
    )
    resp = Response(request_id="R0001", elevator_id="E1")
    row = OutputCsvRow(
        request_id="R0001",
        time_s=1.25,
        src=0,
        dst=10,
        elevator_id="E1",
        event=OutputEvent.ASSIGN,
        floor=0,
    )

    validator.validate_request(req.to_dict())
    validator.validate_elevator_state(state.to_dict())
    validator.validate_response(resp.to_dict())
    validator.validate_output_row(row.to_dict())


def test_rejects_float_floor_in_elevator_state(validator: ContractValidator) -> None:
    bad_state = {
        "elevator_id": "E1",
        "time_s": 1.0,
        "floor": 3.5,
        "queue": [5],
    }
    with pytest.raises(ContractValidationError):
        validator.validate_elevator_state(bad_state)


def test_csv_round_trip_requests_and_output(tmp_path: Path, validator: ContractValidator) -> None:
    config = ConfigLoader.load(CONFIGS_DIR / "office_20f_4e.json", validator=validator)
    reqs = [
        Request("R0001", 0.5, 0, 12),
        Request("R0002", 1.75, 15, 0),
    ]
    req_path = tmp_path / "requests.csv"
    RequestsCsvIO.write(req_path, reqs)
    loaded_reqs = RequestsCsvIO.read(req_path, building=config.building, validator=validator)
    assert loaded_reqs == reqs

    rows = [
        OutputCsvRow("R0001", 0.5, 0, 12, "E1", OutputEvent.ASSIGN, 0),
        OutputCsvRow("R0001", 2.5, 0, 12, "E1", OutputEvent.PICKUP, 0),
        OutputCsvRow("R0001", 15.0, 0, 12, "E1", OutputEvent.DROPOFF, 12),
    ]
    out_path = tmp_path / "output.csv"
    OutputCsvWriter.write(out_path, rows, validator=validator)
    loaded_rows = OutputCsvWriter.read(out_path, validator=validator)
    assert loaded_rows == rows


def test_requests_csv_rejects_non_monotonic_times(tmp_path: Path) -> None:
    req_path = tmp_path / "bad_requests.csv"
    RequestsCsvIO.write(
        req_path,
        [Request("R0001", 5.0, 0, 10), Request("R0002", 2.0, 1, 8)],
    )
    with pytest.raises(ContractValidationError, match="Non-monotonic"):
        RequestsCsvIO.read(req_path)
