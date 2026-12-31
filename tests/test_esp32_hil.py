"""ESP32 TCP protocol, partial-read, fault-injection, and live HIL parity tests."""

from __future__ import annotations

import json
import os
import socket
import threading
import time
from pathlib import Path

import pytest

from src.allocators import (
    ESP32CommunicationError,
    ESP32TcpAllocator,
    MCTDDSAllocator,
)
from src.generator import RequestGenerator, TrafficProfile
from src.io import ConfigLoader, OutputCsvWriter
from src.models import BuildingSpec, ElevatorState, Request, SimulationConfig
from src.simulator import SimulationEngine

CONFIGS_DIR = Path(__file__).resolve().parents[1] / "configs"


class _MockESP32Server:
    """Loopback TCP NDJSON server mimicking the ESP32 firmware with optional fault injection."""

    def __init__(
        self,
        chunk_bytes: int = 0,
        delay_s: float = 0.0,
        drop_after_calls: int = 0,
    ) -> None:
        self.chunk_bytes = chunk_bytes
        self.delay_s = delay_s
        self.drop_after_calls = drop_after_calls
        self.connections_accepted = 0
        self.allocate_calls = 0

        self._stop = threading.Event()
        self._srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv.bind(("127.0.0.1", 0))
        self.port = self._srv.getsockname()[1]
        self._srv.listen(4)
        self._srv.settimeout(0.1)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._alloc = MCTDDSAllocator(weight_by_persons=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        try:
            self._srv.close()
        except OSError:
            pass
        self._thread.join(timeout=2.0)

    def _send_line(self, conn: socket.socket, payload: dict) -> None:
        raw = (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")
        if self.chunk_bytes > 0:
            for i in range(0, len(raw), self.chunk_bytes):
                conn.sendall(raw[i : i + self.chunk_bytes])
                time.sleep(0.0005)
        else:
            conn.sendall(raw)

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            self.connections_accepted += 1
            self._handle_client(conn)

    def _handle_client(self, conn: socket.socket) -> None:
        conn.settimeout(0.2)
        buf = bytearray()
        calls_on_conn = 0
        try:
            while not self._stop.is_set():
                try:
                    chunk = conn.recv(4096)
                except socket.timeout:
                    continue
                if not chunk:
                    break
                buf.extend(chunk)
                while True:
                    nl = buf.find(b"\n")
                    if nl == -1:
                        break
                    line = bytes(buf[:nl])
                    del buf[: nl + 1]
                    msg = json.loads(line.decode("utf-8"))
                    mtype = msg.get("type")
                    if mtype == "INIT":
                        cfg = SimulationConfig(
                            seed=0, building=BuildingSpec.from_dict(msg["building"])
                        )
                        self._alloc.initialize(cfg)
                        self._send_line(conn, {"status": "OK"})
                    elif mtype == "ALLOCATE":
                        self.allocate_calls += 1
                        calls_on_conn += 1
                        if self.drop_after_calls and calls_on_conn == self.drop_after_calls:
                            conn.close()
                            return
                        if self.delay_s > 0:
                            time.sleep(self.delay_s)
                        req = Request.from_dict(msg["request"])
                        states = [ElevatorState.from_dict(s) for s in msg["elevator_states"]]
                        resp = self._alloc.allocate(req, states)
                        self._send_line(conn, resp.to_dict())
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass


@pytest.mark.parametrize("cfg_name", ["office_20f_4e.json", "express_tower_20f_4e.json"])
def test_esp32_tcp_allocator_persistent_partial_reads_parity(
    cfg_name: str, tmp_path: Path
) -> None:
    """Verify single persistent socket, partial TCP reads, and byte-exact output parity."""
    config = ConfigLoader.load(CONFIGS_DIR / cfg_name)
    reqs = RequestGenerator(config).generate(120.0, TrafficProfile.UP_PEAK, 20.0)

    local_res = SimulationEngine(config, MCTDDSAllocator()).run(reqs)

    srv = _MockESP32Server(chunk_bytes=7)  # Force partial TCP packet reads
    srv.start()
    try:
        esp_alloc = ESP32TcpAllocator(
            host="127.0.0.1",
            port=srv.port,
            timeout_ms=500,
            fallback_mode="STRICT",
        )
        esp_res = SimulationEngine(config, esp_alloc).run(reqs)
        assert srv.connections_accepted == 1  # Persistent single TCP connection
        assert srv.allocate_calls == len(reqs)
        assert esp_res.fallback_count == 0
    finally:
        srv.stop()

    p_local = tmp_path / "local.csv"
    p_esp = tmp_path / "esp.csv"
    OutputCsvWriter.write(p_local, local_res.output_rows)
    OutputCsvWriter.write(p_esp, esp_res.output_rows)
    assert p_local.read_bytes() == p_esp.read_bytes()


def test_esp32_tcp_timeout_strict_raises_error() -> None:
    config = ConfigLoader.load(CONFIGS_DIR / "office_20f_4e.json")
    reqs = [Request("R0001", 0.0, 0, 10)]

    srv = _MockESP32Server(delay_s=0.35)
    srv.start()
    try:
        esp_alloc = ESP32TcpAllocator(
            host="127.0.0.1",
            port=srv.port,
            timeout_ms=80,
            fallback_mode="STRICT",
        )
        with pytest.raises(ESP32CommunicationError):
            SimulationEngine(config, esp_alloc).run(reqs)
    finally:
        srv.stop()


def test_esp32_tcp_timeout_fallback_local_completes_cleanly() -> None:
    config = ConfigLoader.load(CONFIGS_DIR / "office_20f_4e.json")
    reqs = [Request("R0001", 0.0, 0, 10), Request("R0002", 1.0, 5, 0)]

    srv = _MockESP32Server(delay_s=0.35)
    srv.start()
    try:
        esp_alloc = ESP32TcpAllocator(
            host="127.0.0.1",
            port=srv.port,
            timeout_ms=80,
            fallback_mode="FALLBACK_LOCAL",
        )
        res = SimulationEngine(config, esp_alloc).run(reqs)
        assert res.metrics.completed_requests == 2
        assert res.fallback_count >= 1
    finally:
        srv.stop()


def test_esp32_tcp_reconnects_after_mid_run_disconnect() -> None:
    config = ConfigLoader.load(CONFIGS_DIR / "office_20f_4e.json")
    reqs = [Request(f"R{i:04d}", float(i), 0, (i % 10) + 1) for i in range(1, 6)]

    # Drop socket on the 3rd allocate call on a connection; client must reconnect & re-INIT
    srv = _MockESP32Server(drop_after_calls=3)
    srv.start()
    try:
        esp_alloc = ESP32TcpAllocator(
            host="127.0.0.1",
            port=srv.port,
            timeout_ms=500,
            fallback_mode="STRICT",
        )
        res = SimulationEngine(config, esp_alloc).run(reqs)
        assert res.metrics.completed_requests == 5
        assert srv.connections_accepted >= 2
    finally:
        srv.stop()


def test_esp32_tcp_circuit_breaker_avoids_repeated_timeouts_when_offline() -> None:
    """When ESP32 is offline in FALLBACK_LOCAL, circuit breaker prevents stalling every call."""
    config = ConfigLoader.load(CONFIGS_DIR / "office_20f_4e.json")
    reqs = [Request(f"R{i:04d}", float(i), 0, (i % 15) + 1) for i in range(1, 21)]

    srv = _MockESP32Server(delay_s=0.30)
    srv.start()
    try:
        esp_alloc = ESP32TcpAllocator(
            host="127.0.0.1",
            port=srv.port,
            timeout_ms=80,
            fallback_mode="FALLBACK_LOCAL",
            reconnect_cooldown_s=10.0,
        )
        t0 = time.perf_counter()
        res = SimulationEngine(config, esp_alloc).run(reqs)
        elapsed_s = time.perf_counter() - t0
        assert res.metrics.completed_requests == 20
        assert res.fallback_count == 20
        # Without circuit breaker: 20 * 80ms = 1.6s+; with circuit breaker: ~0.1s
        assert elapsed_s < 0.6
    finally:
        srv.stop()


@pytest.mark.skipif(
    not os.getenv("ESP32_HOST"),
    reason="Set ESP32_HOST (e.g. elevator-esp32.local or board IP) to run live ESP32-S3 HIL test",
)
def test_live_esp32_hardware_hil_parity(tmp_path: Path) -> None:
    host = os.environ["ESP32_HOST"]
    port = int(os.getenv("ESP32_PORT", "5000"))

    config = ConfigLoader.load(CONFIGS_DIR / "office_20f_4e.json")
    reqs = RequestGenerator(config).generate(90.0, TrafficProfile.UP_PEAK, 20.0)

    local_res = SimulationEngine(config, MCTDDSAllocator()).run(reqs)
    esp_alloc = ESP32TcpAllocator(
        host=host,
        port=port,
        timeout_ms=1000,
        fallback_mode="STRICT",
    )
    esp_res = SimulationEngine(config, esp_alloc).run(reqs)

    p_local = tmp_path / "hil_local.csv"
    p_esp = tmp_path / "hil_esp32.csv"
    OutputCsvWriter.write(p_local, local_res.output_rows)
    OutputCsvWriter.write(p_esp, esp_res.output_rows)
    assert p_local.read_bytes() == p_esp.read_bytes()
    assert esp_alloc.fallback_count == 0
