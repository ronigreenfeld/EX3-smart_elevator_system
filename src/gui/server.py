"""Pure-observer FastAPI + WebSocket backend streaming FrameSnapshots to the Web GUI."""

from __future__ import annotations

import asyncio
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from src.allocators import (
    ETDAllocator,
    FCFSAllocator,
    IAllocator,
    MCTDDSAllocator,
    SCANAllocator,
)
from src.analytics import BenchmarkRunner, BenchmarkScenario
from src.generator import RequestGenerator, TrafficProfile
from src.io import ConfigLoader
from src.models import SimulationConfig
from src.simulator import FrameSnapshot, SimulationEngine

DEFAULT_CONFIGS_DIR = Path(__file__).resolve().parents[2] / "configs"
STATIC_DIR = Path(__file__).resolve().parent / "static"

AVAILABLE_ALGORITHMS = {
    "mct_dds": "MCT-DDS (Smart)",
    "mct_dds_uniform": "MCT-DDS (Uniform)",
    "etd": "ETD (Selfish)",
    "scan": "SCAN (LOOK)",
    "fcfs": "FCFS (FIFO)",
}


def _make_allocator(key: str) -> IAllocator:
    k = key.lower()
    if k == "fcfs":
        return FCFSAllocator()
    if k == "scan":
        return SCANAllocator()
    if k == "etd":
        return ETDAllocator()
    if k == "mct_dds":
        return MCTDDSAllocator(weight_by_persons=True)
    if k == "mct_dds_uniform":
        return MCTDDSAllocator(weight_by_persons=False)
    raise ValueError(f"Unsupported algorithm: '{key}'")


def _serialize_frame(frame: FrameSnapshot) -> dict[str, Any]:
    details = frame.waiting_details_by_floor or {}
    return {
        "time_s": round(frame.time_s, 3),
        "cars": [
            {
                "elevator_id": c.elevator_id,
                "position": round(c.position, 4),
                "velocity": round(c.velocity, 3),
                "status": c.status,
                "persons": c.persons,
                "max_persons": c.max_persons,
                "load_kg": round(c.load_kg, 1),
                "max_weight_kg": c.max_weight_kg,
                "queue": list(c.queue),
            }
            for c in frame.cars
        ],
        "waiting_by_floor": {str(fl): eids for fl, eids in frame.waiting_by_floor.items()},
        "waiting_details_by_floor": {
            str(fl): [{"elevator_id": eid, "dst": dst} for eid, dst in items]
            for fl, items in details.items()
        },
        "completed_count": frame.completed_count,
        "total_requests": frame.total_requests,
        "live_metrics": {
            "avg_ttd_s": round(frame.live_avg_ttd_s, 2),
            "avg_wait_s": round(frame.live_avg_wait_s, 2),
            "p95_wait_s": round(frame.live_p95_wait_s, 2),
            "stops_per_passenger": round(frame.live_stops_per_pax, 2),
            "total_stops": frame.live_total_stops,
        },
    }


def _serialize_building_meta(config: SimulationConfig) -> dict[str, Any]:
    b = config.building
    return {
        "name": b.name,
        "floors": list(b.floors.sorted_floors),
        "lobby_floor": b.lobby_floor(),
        "elevators": [
            {
                "id": e.id,
                "floors": list(e.floors.sorted_floors),
                "min_floor": e.floors.min_floor(),
                "max_floor": e.floors.max_floor(),
                "max_persons": e.max_persons,
                "max_weight_kg": e.max_weight_kg,
            }
            for e in b.elevators
        ],
    }


class BenchmarkRequest(BaseModel):
    config_name: str = "office_20f_4e.json"
    profile: str = "up_peak"
    duration_s: float = Field(default=600.0, gt=0, le=3600)
    rate_per_min: float = Field(default=24.0, gt=0, le=120)


class StartSimCommand(BaseModel):
    config_name: str = "office_20f_4e.json"
    profile: str = "up_peak"
    duration_s: float = Field(default=300.0, gt=0, le=3600)
    rate_per_min: float = Field(default=24.0, gt=0, le=120)
    algorithms: list[str] = Field(
        default_factory=lambda: ["scan", "etd", "mct_dds"], min_length=1, max_length=3
    )
    sample_dt_s: float = Field(default=0.25, ge=0.05, le=1.0)
    autoplay: bool = True


def _execute_simulations(
    config: SimulationConfig,
    cmd: StartSimCommand,
) -> tuple[list[dict[str, Any]], int]:
    """CPU-bound DES execution offloaded to a worker thread via asyncio.to_thread."""
    reqs = RequestGenerator(config).generate(
        duration_s=cmd.duration_s,
        profile=TrafficProfile(cmd.profile),
        rate_per_min=cmd.rate_per_min,
    )
    runs: list[dict[str, Any]] = []
    for algo_key in cmd.algorithms:
        frames: list[dict[str, Any]] = []
        res = SimulationEngine(config, _make_allocator(algo_key)).run(
            reqs,
            sample_dt_s=cmd.sample_dt_s,
            on_frame=lambda f, buf=frames: buf.append(_serialize_frame(f)),
        )
        runs.append(
            {
                "algorithm": algo_key,
                "label": AVAILABLE_ALGORITHMS.get(algo_key, algo_key),
                "frames": frames,
                "metrics": asdict(res.metrics),
                "total_stops": res.total_stops,
                "elapsed_sim_s": round(res.elapsed_sim_s, 1),
            }
        )
    return runs, len(reqs)


def create_app(configs_dir: Path = DEFAULT_CONFIGS_DIR) -> FastAPI:
    """Create the FastAPI application with pure-observer WebSocket streaming."""
    application = FastAPI(title="Smart Elevator DDS Visualizer")

    if STATIC_DIR.exists():
        application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    def _resolve_config(config_name: str) -> SimulationConfig:
        safe_name = Path(config_name).name
        cfg_path = configs_dir / safe_name
        if not cfg_path.is_file():
            raise HTTPException(status_code=404, detail=f"Config '{safe_name}' not found")
        return ConfigLoader.load(cfg_path)

    @application.get("/")
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @application.get("/api/configs")
    async def list_configs() -> dict[str, Any]:
        files = sorted(p.name for p in configs_dir.glob("*.json"))
        return {
            "configs": files,
            "algorithms": AVAILABLE_ALGORITHMS,
            "profiles": [p.value for p in TrafficProfile],
        }

    @application.post("/api/benchmark")
    def run_benchmark(body: BenchmarkRequest) -> dict[str, Any]:
        """Sync handler so FastAPI runs CPU-bound benchmarking in its threadpool."""
        config = _resolve_config(body.config_name)
        reqs = RequestGenerator(config).generate(
            duration_s=body.duration_s,
            profile=TrafficProfile(body.profile),
            rate_per_min=body.rate_per_min,
        )
        rows = BenchmarkRunner.run_suite([BenchmarkScenario(body.profile, config, reqs)])
        return {
            "config": config.building.name,
            "requests": len(reqs),
            "results": [asdict(r) for r in rows],
        }

    @application.websocket("/ws/simulate")
    async def ws_simulate(websocket: WebSocket) -> None:
        await websocket.accept()

        runs: list[dict[str, Any]] = []
        frame_idx = 0
        max_frames = 0
        playing = False
        speed = 5.0
        sample_dt_s = 0.25

        async def send_current_frame() -> None:
            if not runs:
                return
            panels = []
            max_panel_time = 0.0
            for run in runs:
                frames = run["frames"]
                idx = min(frame_idx, len(frames) - 1)
                frame_data = frames[idx]
                if frame_data["time_s"] > max_panel_time:
                    max_panel_time = frame_data["time_s"]
                panels.append(
                    {
                        "algorithm": run["algorithm"],
                        "label": run["label"],
                        "frame": frame_data,
                        "done": frame_idx >= len(frames) - 1,
                        "elapsed_sim_s": run["elapsed_sim_s"],
                    }
                )
            await websocket.send_json(
                {
                    "type": "frame",
                    "sim_time_s": round(max_panel_time, 3),
                    "frame_index": frame_idx,
                    "total_frames": max_frames,
                    "playing": playing,
                    "speed": speed,
                    "panels": panels,
                }
            )

        try:
            while True:
                timeout = max(0.015, sample_dt_s / speed) if (playing and runs) else None
                try:
                    msg = await asyncio.wait_for(websocket.receive_json(), timeout=timeout)
                except asyncio.TimeoutError:
                    if frame_idx + 1 < max_frames:
                        frame_idx += 1
                        await send_current_frame()
                    else:
                        playing = False
                        await send_current_frame()
                    continue

                cmd = msg.get("cmd")
                if cmd == "start":
                    try:
                        start_cmd = StartSimCommand(**{k: v for k, v in msg.items() if k != "cmd"})
                        config = _resolve_config(start_cmd.config_name)
                        runs, req_count = await asyncio.to_thread(
                            _execute_simulations, config, start_cmd
                        )
                        sample_dt_s = start_cmd.sample_dt_s
                        max_frames = max((len(r["frames"]) for r in runs), default=0)
                        frame_idx = 0
                        playing = start_cmd.autoplay

                        # Send static building meta & final run summaries ONCE in init
                        await websocket.send_json(
                            {
                                "type": "init",
                                "building": _serialize_building_meta(config),
                                "total_frames": max_frames,
                                "sample_dt_s": sample_dt_s,
                                "request_count": req_count,
                                "summaries": [
                                    {
                                        "algorithm": r["algorithm"],
                                        "label": r["label"],
                                        "metrics": r["metrics"],
                                        "total_stops": r["total_stops"],
                                        "elapsed_sim_s": r["elapsed_sim_s"],
                                    }
                                    for r in runs
                                ],
                            }
                        )
                        await send_current_frame()
                    except (ValidationError, HTTPException, ValueError) as exc:
                        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
                        await websocket.send_json({"type": "error", "message": detail})

                elif cmd == "play":
                    if runs and frame_idx >= max_frames - 1:
                        frame_idx = 0
                    playing = True
                    await send_current_frame()

                elif cmd == "pause":
                    playing = False
                    await send_current_frame()

                elif cmd == "step":
                    playing = False
                    if runs and frame_idx + 1 < max_frames:
                        frame_idx += 1
                    await send_current_frame()

                elif cmd == "seek":
                    target_idx = int(msg.get("frame_index", 0))
                    if runs:
                        frame_idx = max(0, min(max_frames - 1, target_idx))
                    await send_current_frame()

                elif cmd == "speed":
                    speed = max(0.5, min(40.0, float(msg.get("value", 5.0))))
                    await send_current_frame()

                elif cmd == "reset":
                    playing = False
                    frame_idx = 0
                    await send_current_frame()

        except WebSocketDisconnect:
            return

    return application


app = create_app()
