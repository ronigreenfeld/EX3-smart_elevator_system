"""Stateless Wi-Fi TCP (NDJSON) allocator client for the ESP32 microcontroller."""

from __future__ import annotations

import json
import logging
import socket
import time
from typing import Literal

from src.allocators.base import IAllocator
from src.allocators.mct_dds import MCTDDSAllocator
from src.models.contract import (
    ElevatorState,
    Request,
    Response,
    SimulationConfig,
)
from src.simulator.queue_policy import IQueuePolicy, LOOKQueuePolicy

logger = logging.getLogger(__name__)


class ESP32CommunicationError(RuntimeError):
    """Raised in STRICT mode when ESP32 TCP communication fails or times out."""


class ESP32TcpAllocator(IAllocator):
    """Stateless TCP/NDJSON client delegating allocate() to an ESP32 over Wi-Fi.

    Maintains a single persistent TCP socket (with TCP_NODELAY) from initialize()
    through close(), reconnecting only on disconnect. Every call sends a fresh
    {request, elevator_states} snapshot to guarantee zero state drift.
    """

    def __init__(
        self,
        host: str = "elevator-esp32.local",
        port: int = 5000,
        timeout_ms: int = 500,
        fallback_mode: Literal["FALLBACK_LOCAL", "STRICT"] = "FALLBACK_LOCAL",
        fallback_allocator: IAllocator | None = None,
        nominal_weight_kg: float = 75.0,
        reconnect_cooldown_s: float = 10.0,
    ) -> None:
        if fallback_mode not in ("FALLBACK_LOCAL", "STRICT"):
            raise ValueError(f"Invalid fallback_mode: '{fallback_mode}'")
        self.host = host
        self.port = int(port)
        self.timeout_ms = int(timeout_ms)
        self.fallback_mode = fallback_mode
        self.nominal_weight_kg = float(nominal_weight_kg)
        self.reconnect_cooldown_s = max(0.0, float(reconnect_cooldown_s))
        self.fallback_allocator: IAllocator = (
            fallback_allocator
            if fallback_allocator is not None
            else MCTDDSAllocator(nominal_weight_kg=self.nominal_weight_kg)
        )
        self.fallback_count: int = 0
        self.call_latencies_ms: list[float] = []

        self._policy = LOOKQueuePolicy()
        self._config: SimulationConfig | None = None
        self._sock: socket.socket | None = None
        self._rx_buf = bytearray()
        self._cooldown_until: float = 0.0

    def queue_policy(self) -> IQueuePolicy:
        return self._policy

    def _timeout_s(self) -> float:
        return max(0.01, self.timeout_ms / 1000.0)

    def _close_socket(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        self._rx_buf.clear()

    def _connect(self) -> None:
        self._close_socket()
        # Prefer IPv4 resolution (avoids Windows mDNS IPv6 link-local connect timeouts)
        try:
            infos = socket.getaddrinfo(self.host, self.port, socket.AF_INET, socket.SOCK_STREAM)
            addr = infos[0][4]
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(self._timeout_s())
            sock.connect(addr)
        except OSError:
            sock = socket.create_connection((self.host, self.port), timeout=self._timeout_s())
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._sock = sock

    def _send_and_recv_json(self, payload: dict) -> dict:
        """Send one NDJSON line and read one complete '\\n'-terminated JSON line within timeout_ms."""
        if self._sock is None:
            self._connect()
        assert self._sock is not None

        deadline = time.monotonic() + self._timeout_s()
        wire = (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")

        self._sock.settimeout(max(0.001, deadline - time.monotonic()))
        self._sock.sendall(wire)

        # Accumulate partial TCP reads until '\n'
        while True:
            nl_idx = self._rx_buf.find(b"\n")
            if nl_idx != -1:
                line = bytes(self._rx_buf[:nl_idx])
                del self._rx_buf[: nl_idx + 1]
                return json.loads(line.decode("utf-8"))

            remaining = deadline - time.monotonic()
            if remaining <= 0.0:
                raise TimeoutError(f"ESP32 response timed out after {self.timeout_ms} ms")

            self._sock.settimeout(remaining)
            chunk = self._sock.recv(4096)
            if not chunk:
                raise ConnectionError("ESP32 closed TCP connection unexpectedly")
            self._rx_buf.extend(chunk)

    def _send_init_handshake(self, config: SimulationConfig) -> None:
        init_payload = {
            "type": "INIT",
            "nominal_weight_kg": self.nominal_weight_kg,
            "building": config.building.to_dict(),
        }
        reply = self._send_and_recv_json(init_payload)
        if reply.get("status") != "OK":
            raise ESP32CommunicationError(f"ESP32 INIT rejected: {reply}")

    def initialize(self, config: SimulationConfig) -> None:
        self._config = config
        self.fallback_count = 0
        self.call_latencies_ms.clear()
        self._cooldown_until = 0.0
        self.fallback_allocator.initialize(config)

        try:
            self._connect()
            self._send_init_handshake(config)
        except (OSError, TimeoutError, json.JSONDecodeError, ESP32CommunicationError) as exc:
            self._close_socket()
            if self.fallback_mode == "STRICT":
                raise ESP32CommunicationError(
                    f"ESP32 INIT failed ({self.host}:{self.port}): {exc}"
                ) from exc
            self._cooldown_until = time.monotonic() + self.reconnect_cooldown_s
            logger.warning("ESP32 INIT failed (%s); cooling down %.1fs: %s", self.host, self.reconnect_cooldown_s, exc)

    def allocate(
        self, request: Request, elevator_states: list[ElevatorState]
    ) -> Response:
        # Circuit breaker: avoid blocking every call when ESP32 is offline in FALLBACK_LOCAL
        if self.fallback_mode == "FALLBACK_LOCAL" and time.monotonic() < self._cooldown_until:
            self.fallback_count += 1
            return self.fallback_allocator.allocate(request, elevator_states)

        payload = {
            "type": "ALLOCATE",
            "request": request.to_dict(),
            "elevator_states": [st.to_dict() for st in elevator_states],
        }
        t0 = time.perf_counter()
        last_exc: Exception | None = None

        # Try on persistent connection; reconnect once if socket dropped
        for attempt in range(2):
            try:
                if self._sock is None:
                    self._connect()
                    if self._config is not None:
                        self._send_init_handshake(self._config)
                reply = self._send_and_recv_json(payload)
                if "error" in reply:
                    raise ESP32CommunicationError(f"ESP32 error: {reply['error']}")
                resp = Response.from_dict(reply)
                if resp.request_id != request.request_id:
                    raise ESP32CommunicationError(
                        f"Mismatched request_id: expected {request.request_id}, got {resp.request_id}"
                    )
                self.call_latencies_ms.append((time.perf_counter() - t0) * 1000.0)
                return resp
            except (OSError, TimeoutError, KeyError, ValueError, ESP32CommunicationError) as exc:
                last_exc = exc
                self._close_socket()
                # Do not retry on timeout in STRICT/FALLBACK if already timed out
                if isinstance(exc, TimeoutError) or attempt == 1:
                    break

        if self.fallback_mode == "STRICT":
            raise ESP32CommunicationError(
                f"ESP32 ALLOCATE failed for {request.request_id}: {last_exc}"
            ) from last_exc

        self._cooldown_until = time.monotonic() + self.reconnect_cooldown_s
        self.fallback_count += 1
        logger.warning(
            "ESP32 ALLOCATE failed for %s (%s); cooling down %.1fs (fallback_count=%d)",
            request.request_id,
            last_exc,
            self.reconnect_cooldown_s,
            self.fallback_count,
        )
        return self.fallback_allocator.allocate(request, elevator_states)

    def close(self) -> None:
        self._close_socket()
        self.fallback_allocator.close()
