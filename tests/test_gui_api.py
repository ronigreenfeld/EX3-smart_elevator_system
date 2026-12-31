"""API and WebSocket pure-observer tests for the local Web GUI."""

from __future__ import annotations

from fastapi.testclient import TestClient

from src.gui.server import create_app


def test_gui_rest_endpoints() -> None:
    client = TestClient(create_app())

    r_root = client.get("/")
    assert r_root.status_code == 200
    assert "Smart Elevator DDS" in r_root.text

    r_cfg = client.get("/api/configs")
    assert r_cfg.status_code == 200
    payload = r_cfg.json()
    assert "office_20f_4e.json" in payload["configs"]
    assert "mct_dds" in payload["algorithms"]
    assert "up_peak" in payload["profiles"]

    r_404 = client.post("/api/benchmark", json={"config_name": "../nonexistent.json"})
    assert r_404.status_code == 404

    r_bench = client.post(
        "/api/benchmark",
        json={
            "config_name": "office_20f_4e.json",
            "profile": "up_peak",
            "duration_s": 120.0,
            "rate_per_min": 18.0,
        },
    )
    assert r_bench.status_code == 200
    bench_data = r_bench.json()
    assert bench_data["requests"] > 0
    assert len(bench_data["results"]) == 5


def test_gui_websocket_streams_pure_frame_snapshots() -> None:
    client = TestClient(create_app())
    with client.websocket_connect("/ws/simulate") as ws:
        ws.send_json(
            {
                "cmd": "start",
                "config_name": "express_tower_20f_4e.json",
                "profile": "mixed",
                "duration_s": 120.0,
                "rate_per_min": 18.0,
                "algorithms": ["scan", "etd", "mct_dds"],
                "sample_dt_s": 0.5,
                "autoplay": False,
            }
        )
        init_msg = ws.receive_json()
        assert init_msg["type"] == "init"
        assert init_msg["building"]["name"] == "Apex Express Tower"
        assert init_msg["total_frames"] > 1
        # Final run summaries sent ONCE in init for all 3 algorithms
        assert len(init_msg["summaries"]) == 3
        assert "metrics" in init_msg["summaries"][0]

        frame0 = ws.receive_json()
        assert frame0["type"] == "frame"
        assert frame0["frame_index"] == 0
        assert "sim_time_s" in frame0
        assert "final_metrics" not in frame0["panels"][0]
        assert len(frame0["panels"]) == 3
        assert [p["algorithm"] for p in frame0["panels"]] == ["scan", "etd", "mct_dds"]
        assert len(frame0["panels"][0]["frame"]["cars"]) == 4
        assert "waiting_details_by_floor" in frame0["panels"][0]["frame"]
        assert "live_metrics" in frame0["panels"][0]["frame"]

        # Step forward
        ws.send_json({"cmd": "step"})
        frame1 = ws.receive_json()
        assert frame1["frame_index"] == 1

        # Seek to end and verify global sim_time_s tracks the longest-running panel
        last_idx = init_msg["total_frames"] - 1
        ws.send_json({"cmd": "seek", "frame_index": last_idx})
        frame_end = ws.receive_json()
        assert frame_end["frame_index"] == last_idx
        max_panel_t = max(p["frame"]["time_s"] for p in frame_end["panels"])
        assert frame_end["sim_time_s"] == max_panel_t
        for panel in frame_end["panels"]:
            assert panel["done"] is True
            assert panel["frame"]["completed_count"] == panel["frame"]["total_requests"]

        # Reset back to 0
        ws.send_json({"cmd": "reset"})
        frame_reset = ws.receive_json()
        assert frame_reset["frame_index"] == 0


def test_gui_websocket_rejects_out_of_bounds_start_command() -> None:
    client = TestClient(create_app())
    with client.websocket_connect("/ws/simulate") as ws:
        ws.send_json(
            {
                "cmd": "start",
                "config_name": "office_20f_4e.json",
                "duration_s": 100000,  # exceeds 3600s limit
            }
        )
        err = ws.receive_json()
        assert err["type"] == "error"


def test_gui_custom_building_builder_and_export() -> None:
    from src.io import ContractValidator

    client = TestClient(create_app())
    spec = {
        "min_floor": -1,
        "max_floor": 12,
        "num_elevators": 3,
        "max_persons": 8,
        "max_speed": 2.5,
        "seed": 77,
    }
    res = client.post("/api/custom-config", json=spec)
    assert res.status_code == 200
    cfg_json = res.json()
    ContractValidator().validate_simulation_config(cfg_json)
    assert len(cfg_json["building"]["elevators"]) == 3

    with client.websocket_connect("/ws/simulate") as ws:
        ws.send_json(
            {
                "cmd": "start",
                "config_name": "__custom__",
                "custom_building": spec,
                "profile": "up_peak",
                "duration_s": 90.0,
                "rate_per_min": 18.0,
                "algorithms": ["scan", "mct_dds"],
                "sample_dt_s": 0.5,
                "autoplay": False,
            }
        )
        init_msg = ws.receive_json()
        assert init_msg["type"] == "init"
        assert len(init_msg["building"]["elevators"]) == 3
        frame0 = ws.receive_json()
        assert frame0["type"] == "frame"
        assert len(frame0["panels"][0]["frame"]["cars"]) == 3
