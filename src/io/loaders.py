"""JSON configuration loader and CSV readers/writers for requests and outputs."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Iterable

from src.io.validator import ContractValidationError, ContractValidator
from src.models.contract import (
    BuildingSpec,
    OutputCsvRow,
    Request,
    SimulationConfig,
)

REQUESTS_CSV_FIELDS = ("request_id", "time_s", "src", "dst")
OUTPUT_CSV_FIELDS = ("request_id", "time_s", "src", "dst", "elevator_id", "event", "floor")


class ConfigLoader:
    """Loads and validates SimulationConfig JSON files."""

    @staticmethod
    def load(
        path: str | Path,
        validate: bool = True,
        validator: ContractValidator | None = None,
    ) -> SimulationConfig:
        file_path = Path(path)
        with file_path.open("r", encoding="utf-8") as fh:
            raw = json.load(fh)
        if validate:
            (validator or ContractValidator()).validate_simulation_config(raw)
        return SimulationConfig.from_dict(raw)


class RequestsCsvIO:
    """Reads and writes RequestsCsvRow CSV files."""

    @staticmethod
    def read(
        path: str | Path,
        validate: bool = True,
        building: BuildingSpec | None = None,
        validator: ContractValidator | None = None,
    ) -> list[Request]:
        file_path = Path(path)
        active_validator = (validator or ContractValidator()) if validate else None
        requests: list[Request] = []
        seen_ids: set[str] = set()
        prev_time = -1.0

        with file_path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            if tuple(reader.fieldnames or ()) != REQUESTS_CSV_FIELDS:
                raise ContractValidationError(
                    f"Invalid requests CSV header: expected {REQUESTS_CSV_FIELDS}, got {reader.fieldnames}"
                )
            for idx, row in enumerate(reader, start=2):
                if None in row or any(v is None for v in row.values()):
                    raise ContractValidationError(
                        f"Malformed requests CSV row (extra or missing columns) at line {idx}"
                    )
                try:
                    parsed = {
                        "request_id": row["request_id"],
                        "time_s": float(row["time_s"]),
                        "src": int(row["src"]),
                        "dst": int(row["dst"]),
                    }
                except (ValueError, TypeError) as exc:
                    raise ContractValidationError(
                        f"Malformed requests CSV value at line {idx}: {exc}"
                    ) from exc
                if active_validator is not None:
                    active_validator.validate_request(parsed, building=building)
                if parsed["request_id"] in seen_ids:
                    raise ContractValidationError(
                        f"Duplicate request_id '{parsed['request_id']}' at CSV line {idx}"
                    )
                if parsed["time_s"] < prev_time:
                    raise ContractValidationError(
                        f"Non-monotonic time_s ({parsed['time_s']} < {prev_time}) at CSV line {idx}"
                    )
                seen_ids.add(parsed["request_id"])
                prev_time = parsed["time_s"]
                requests.append(Request.from_dict(parsed))
        return requests

    @staticmethod
    def write(path: str | Path, requests: Iterable[Request]) -> None:
        file_path = Path(path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        with file_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=REQUESTS_CSV_FIELDS)
            writer.writeheader()
            for req in requests:
                writer.writerow(
                    {
                        "request_id": req.request_id,
                        "time_s": f"{req.time_s:.3f}",
                        "src": req.src,
                        "dst": req.dst,
                    }
                )


class OutputCsvWriter:
    """Writes and reads OutputCsvRow CSV files."""

    @staticmethod
    def write(
        path: str | Path,
        rows: Iterable[OutputCsvRow],
        validate: bool = True,
        validator: ContractValidator | None = None,
    ) -> None:
        file_path = Path(path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        active_validator = (validator or ContractValidator()) if validate else None

        with file_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=OUTPUT_CSV_FIELDS)
            writer.writeheader()
            for row in rows:
                as_dict = row.to_dict()
                if active_validator is not None:
                    active_validator.validate_output_row(as_dict)
                writer.writerow(
                    {
                        "request_id": row.request_id,
                        "time_s": f"{row.time_s:.3f}",
                        "src": row.src,
                        "dst": row.dst,
                        "elevator_id": row.elevator_id,
                        "event": row.event.value,
                        "floor": row.floor,
                    }
                )

    @staticmethod
    def read(
        path: str | Path,
        validate: bool = True,
        validator: ContractValidator | None = None,
    ) -> list[OutputCsvRow]:
        file_path = Path(path)
        active_validator = (validator or ContractValidator()) if validate else None
        rows: list[OutputCsvRow] = []

        with file_path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            if tuple(reader.fieldnames or ()) != OUTPUT_CSV_FIELDS:
                raise ContractValidationError(
                    f"Invalid output CSV header: expected {OUTPUT_CSV_FIELDS}, got {reader.fieldnames}"
                )
            for idx, row in enumerate(reader, start=2):
                if None in row or any(v is None for v in row.values()):
                    raise ContractValidationError(
                        f"Malformed output CSV row (extra or missing columns) at line {idx}"
                    )
                try:
                    parsed = {
                        "request_id": row["request_id"],
                        "time_s": float(row["time_s"]),
                        "src": int(row["src"]),
                        "dst": int(row["dst"]),
                        "elevator_id": row["elevator_id"],
                        "event": row["event"],
                        "floor": int(row["floor"]),
                    }
                except (ValueError, TypeError) as exc:
                    raise ContractValidationError(
                        f"Malformed output CSV value at line {idx}: {exc}"
                    ) from exc
                if active_validator is not None:
                    active_validator.validate_output_row(parsed)
                rows.append(OutputCsvRow.from_dict(parsed))
        return rows
