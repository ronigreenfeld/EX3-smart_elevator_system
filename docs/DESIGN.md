# Software Design Document (DESIGN — HLD & LLD)
**Smart Elevator Destination Dispatch System**

> Defines the system architecture (**Part A: High-Level Design**) and object-oriented implementation blueprint (**Part B: Low-Level Design**), aligned with [SRS.md](SRS.md) and [shared_class_contract.schema.json](../schemas/shared_class_contract.schema.json).

---

# Part A: High-Level Design (HLD)

## 1. Architectural Principles
1. **Simulator–Allocator Decoupling**: The PC simulator is the single source of physical truth (analytical segment motion, stochastic boarding times, capacity enforcement). Allocators implement a **stateless** `IAllocator` interface (`Request + ElevatorState[] -> Response`), making local Python allocators and remote ESP32 hardware interchangeable with zero state drift.
2. **Discrete-Event Simulation (DES) + Analytical Kinematics**: The simulator advances via a priority-queue event loop (`heapq`) at exact event timestamps (`REQUEST_ARRIVAL`, `CAR_ARRIVAL`, `DOOR_OPENED`, `BOARDING_DONE`, `DOOR_CLOSED`) with zero numerical integration overshoot. Continuous `position(t)` and `velocity(t)` are evaluated analytically on demand for $f_{\text{commit}}$ and GUI frame sampling.
3. **Shared Queue Policy (`IQueuePolicy`)**: Both `ElevatorCar` and allocators share the exact same `IQueuePolicy` (`FIFOQueuePolicy` for `FCFS`, `LOOKQueuePolicy` for `SCAN`/`ETD`/`MCT-DDS`/`ESP32`), preventing baseline distortion and eliminating route-prediction drift.
4. **Contract-First Validation**: All JSON configs, CSV files, and wire payloads are validated against `schemas/shared_class_contract.schema.json` (Draft 2020-12).
5. **Deterministic Reproducibility**: Independent RNG streams seeded from `SimulationConfig.seed` isolate traffic generation from simulator boarding-time sampling.

## 2. Component Architecture

```mermaid
flowchart TB
    subgraph Contracts["1. Contract & Schema Layer"]
        SCHEMA["shared_class_contract.schema.json"]
        VALIDATOR["ContractValidator (Draft 2020-12)"]
        MODELS["Domain Models"]
        SCHEMA --> VALIDATOR --> MODELS
    end

    subgraph DataGen["2. Traffic Generation"]
        GEN["RequestGenerator (Seeded Poisson)"]
        REQCSV["requests.csv (RequestsCsvRow)"]
        MODELS --> GEN --> REQCSV
    end

    subgraph CoreSim["3. PC Simulation Engine (Python DES)"]
        ENGINE["SimulationEngine (Priority-Queue DES)"]
        KIN["Analytical Kinematics & Commit-Point"]
        QPOL["IQueuePolicy (FIFO / LOOK)"]
        CAR["ElevatorCar State Machines"]
        EXPORTER["OutputCsvWriter (OutputCsvRow)"]
        ENGINE --> KIN
        ENGINE --> CAR
        CAR --> QPOL
        ENGINE --> EXPORTER
    end

    subgraph AllocLayer["4. Stateless Allocation Layer"]
        IFACE["IAllocator"]
        MCT["MCTDDSAllocator"]
        ETD["ETDAllocator"]
        SCAN["SCANAllocator"]
        FCFS["FCFSAllocator"]
        ESPCLIENT["ESP32TcpAllocator (Timeout + Fallback)"]
        IFACE --> MCT
        IFACE --> ETD
        IFACE --> SCAN
        IFACE --> FCFS
        IFACE --> ESPCLIENT
    end

    subgraph ESP["5. ESP32 Controller (C++ / Wi-Fi TCP)"]
        WIFI["TCP NDJSON Server (ArduinoJson v7, 8KB RX)"]
        ESPCORE["MCT-DDS Core (Static Arrays, Zero Heap)"]
        WIFI <--> ESPCORE
    end

    subgraph UI["6. Analytics & Web GUI"]
        METRICS["MetricsCalculator & BenchmarkRunner"]
        API["FastAPI + WebSocket"]
        CANVAS["HTML5 Canvas Dashboard"]
        API <--> CANVAS
    end

    MODELS --> ENGINE
    REQCSV --> ENGINE
    ENGINE <-->|"Request + ElevatorState[] / Response"| IFACE
    ESPCLIENT -. "Wi-Fi TCP NDJSON (500ms Timeout)" .-> WIFI
    ESPCLIENT -. "FALLBACK_LOCAL" .-> MCT
    EXPORTER --> METRICS --> API
    ENGINE -->|"Live Snapshots"| API
```

## 3. Runtime Flows

### 3.1 Request Lifecycle
```mermaid
sequenceDiagram
    participant REQ as requests.csv
    participant SIM as SimulationEngine
    participant CAR as ElevatorCar[]
    participant ALG as IAllocator
    participant OUT as OutputCsvWriter

    SIM->>ALG: initialize(SimulationConfig)
    loop Next exact event in DES priority queue
        REQ-->>SIM: REQUEST_ARRIVAL at exact time_s
        SIM->>CAR: to_state(time_s) [analytical pos -> f_commit]
        CAR-->>SIM: ElevatorState[]
        SIM->>ALG: allocate(Request, ElevatorState[])
        ALG-->>SIM: Response(request_id, elevator_id)
        SIM->>CAR: assign_passenger(elevator_id, Passenger) [via IQueuePolicy]
        SIM->>OUT: record(ASSIGN, floor=src, time_s)
        Note over SIM,CAR: Exact analytical CAR_ARRIVAL / DOOR_OPENED / BOARDING_DONE / DOOR_CLOSED
        CAR-->>SIM: PICKUP / DROPOFF events at exact timestamps
        SIM->>OUT: record(PICKUP/DROPOFF)
    end
```

### 3.2 PC ↔ ESP32 Protocol (Stateless NDJSON over TCP)
1. **Framing & Partial-Read Handling**: Every message is a single UTF-8 JSON line terminated by `\n` (NDJSON). Both `ESP32TcpAllocator` (Python deadline-bounded loop reading until `\n`) and `TcpJsonServer` (ESP32 `8192 B` RX line buffer with overflow guard) accumulate partial TCP packets until `\n`.
2. **Startup (`INIT`)**: PC sends static elevator specs (`id`, `floors`, capacities, kinematics, door timings, `boarding_time_s.mean`). ESP32 replies `{"status":"OK"}\n`.
3. **Per-Call (`ALLOCATE`)**: PC sends `{"type":"ALLOCATE","request":<Request>,"elevator_states":[<ElevatorState>,...]}\n`. ESP32 replies `<Response>\n` (`{"request_id":"...","elevator_id":"..."}\n`).
4. **Resilience (`timeout_ms = 500`)**:
   - `FALLBACK_LOCAL` (default for GUI/interactive runs): logs warning, increments `fallback_count`, delegates to local `MCTDDSAllocator` so UI never freezes.
   - `STRICT` (default for HIL tests): raises `ESP32CommunicationError` immediately.

## 4. Repository Layout

```text
├── README.md
├── pyproject.toml
├── .gitignore
├── schemas/
│   └── shared_class_contract.schema.json
├── docs/
│   ├── SRS.md
│   ├── DESIGN.md
│   ├── TESTING.md
│   └── RESULTS.md
├── configs/                    # Sample SimulationConfig JSONs
├── src/
│   ├── models/                 # Schema-aligned dataclasses
│   ├── io/                     # ContractValidator, ConfigLoader, CSV I/O
│   ├── generator/              # RequestGenerator
│   ├── simulator/              # Kinematics, ElevatorCar, SimulationEngine
│   ├── allocators/             # IAllocator, FCFS, SCAN, ETD, MCT-DDS, ESP32TcpAllocator
│   ├── analytics/              # MetricsCalculator, BenchmarkRunner
│   ├── gui/                    # FastAPI + WebSocket + HTML5 Canvas
│   └── cli.py                  # Unified CLI entry point
├── esp32/                      # C++17 PlatformIO firmware for ESP32-S3-Zero + PC parity harness
└── tests/                      # pytest suite (82 tests: 81 offline + 1 live ESP32 HIL)
```

---

# Part B: Low-Level Design (LLD)

## 5. Class Diagram

```mermaid
classDiagram
    class FloorSet {
        +floors: frozenset~int~
        +sorted_floors: tuple~int~
        +from_json(raw: dict | list) FloorSet
        +to_json() dict | list
        +contains(floor: int) bool
        +min_floor() int
        +max_floor() int
        +nearest_in_direction(pos: float, direction: int, bound_floor: int | None) int
    }

    class BoardingTimeSpec {
        +mean: float
        +std: float
        +min: float
        +sample(rng: Random) float
    }

    class ElevatorSpec {
        +id: str
        +floors: FloorSet
        +initial_floor: int
        +max_weight_kg: float
        +max_persons: int
        +door_open_s: float
        +door_close_s: float
        +max_speed_floors_per_s: float
        +acceleration_floors_per_s2: float
        +boarding_time_s: BoardingTimeSpec
    }

    class BuildingSpec {
        +name: str
        +floors: FloorSet
        +elevators: list~ElevatorSpec~
        +address: str | None
        +metadata: BuildingMetadata | None
        +lobby_floor() int
        +eligible_elevators(src: int, dst: int) list~ElevatorSpec~
    }

    class SimulationConfig {
        +seed: int
        +building: BuildingSpec
    }

    class Request {
        +request_id: str
        +time_s: float
        +src: int
        +dst: int
    }

    class ElevatorState {
        +elevator_id: str
        +time_s: float
        +floor: int
        +queue: list~int~
        +persons: int
        +load_kg: float
    }

    class Response {
        +request_id: str
        +elevator_id: str
    }

    class OutputCsvRow {
        +request_id: str
        +time_s: float
        +src: int
        +dst: int
        +elevator_id: str
        +event: OutputEvent
        +floor: int
    }

    class IQueuePolicy {
        <<interface>>
        +insert(start_floor: int, queue: list~int~, src: int, dst: int, force_after_first: bool) list~int~
        +insert_stop(start_floor: int, queue: list~int~, stop: int) list~int~
    }

    class FIFOQueuePolicy
    class LOOKQueuePolicy

    class IAllocator {
        <<interface>>
        +queue_policy() IQueuePolicy
        +initialize(config: SimulationConfig) None
        +allocate(request: Request, elevator_states: list~ElevatorState~) Response
        +close() None
    }

    class MCTDDSAllocator {
        +nominal_weight_kg: float
        +weight_by_persons: bool
        +score_elevator(spec: ElevatorSpec, state: ElevatorState, request: Request, force_after_first: bool) float
    }

    class ESP32TcpAllocator {
        +host: str
        +port: int
        +timeout_ms: int
        +fallback_mode: str
        +fallback_count: int
    }

    class ElevatorCar {
        +spec: ElevatorSpec
        +queue_policy: IQueuePolicy
        +status: CarStatus
        +queue: list~int~
        +onboard: list~Passenger~
        +waiting_assigned: list~Passenger~
        +assign_passenger(passenger: Passenger, now_s: float) bool
        +position_and_velocity(now_s: float) tuple~float, float~
        +next_committable_floor(now_s: float) int
        +to_state(now_s: float) ElevatorState
    }

    class SimulationEngine {
        +config: SimulationConfig
        +allocator: IAllocator
        +nominal_weight_kg: float
        +run(requests: list~Request~, sample_dt_s: float | None, on_frame: Callable | None) SimulationResult
    }

    SimulationConfig *-- BuildingSpec
    BuildingSpec *-- FloorSet
    BuildingSpec *-- ElevatorSpec
    ElevatorSpec *-- FloorSet
    ElevatorSpec *-- BoardingTimeSpec
    IQueuePolicy <|.. FIFOQueuePolicy
    IQueuePolicy <|.. LOOKQueuePolicy
    IAllocator <|.. FCFSAllocator
    IAllocator <|.. SCANAllocator
    IAllocator <|.. ETDAllocator
    IAllocator <|.. MCTDDSAllocator
    IAllocator <|.. ESP32TcpAllocator
    IAllocator --> IQueuePolicy
    ESP32TcpAllocator o-- IAllocator : fallback
    SimulationEngine *-- ElevatorCar
    ElevatorCar --> IQueuePolicy
    SimulationEngine --> IAllocator
    SimulationEngine --> SimulationConfig
```

## 6. `ElevatorCar` State Machine

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> MOVING : queue non-empty & next_stop != floor
    IDLE --> DOOR_OPENING : queue non-empty & next_stop == floor & has_servable_pax
    MOVING --> DOOR_OPENING : CAR_ARRIVAL at next_stop (v == 0)
    DOOR_OPENING --> BOARDING : DOOR_OPENED (elapsed == door_open_s)
    BOARDING --> DOOR_CLOSING : BOARDING_DONE (alighting & boarding complete)
    DOOR_CLOSING --> IDLE : DOOR_CLOSED & queue empty
    DOOR_CLOSING --> DOOR_OPENING : DOOR_CLOSED & next_stop == floor & has_servable_pax
    DOOR_CLOSING --> MOVING : DOOR_CLOSED & next_stop != floor
```

**Boarding & Full-Car Loop Prevention Rules**:
1. Alight all `onboard` passengers with `dst == current_floor` first (emit `DROPOFF`, release `persons` & `load_kg`).
2. Board `waiting_assigned` passengers with `src == current_floor` in FIFO order while `persons + 1 <= max_persons` and `load_kg + weight_kg <= max_weight_kg` (emit `PICKUP`, accumulate sampled `boarding_time_s`).
3. If waiting passengers remain at `current_floor` due to capacity, `current_floor` is **not** left at the head of `queue` (preventing an infinite open/close loop); it is deferred **after the next dropoff stop** so the car departs (`MOVING`), unloads, and returns.

## 7. Public Interfaces & Parameters

### `src/models/`
- `FloorSet`: `from_json(raw)`, `to_json()`, `contains(floor: int) -> bool`, `min_floor() -> int`, `max_floor() -> int`, `nearest_in_direction(pos: float, direction: int, bound_floor: int | None = None) -> int`.
- `BoardingTimeSpec`: `mean: float`, `std: float`, `min: float`; `sample(rng: Random) -> float`.
- `ElevatorSpec`, `BuildingMetadata`, `BuildingSpec`, `SimulationConfig`: 1:1 frozen dataclasses matching schema. `BuildingSpec` adds `lobby_floor() -> int` and `eligible_elevators(src: int, dst: int) -> list[ElevatorSpec]`.
- `Request`, `ElevatorState`, `Response`, `OutputCsvRow`: 1:1 frozen dataclasses with `to_dict()` / `from_dict()`.

### `src/io/`
- `ContractValidator(schema_path: Path)`: `validate_simulation_config(data)`, `validate_request(data)`, `validate_elevator_state(data)`, `validate_response(data)`, `validate_output_row(data)` — Draft 2020-12 + semantic checks (`initial_floor ∈ elevator.floors`, `elevator.floors ⊆ building.floors`, unique `elevator.id`).
- `ConfigLoader.load(path: Path, validate: bool = True) -> SimulationConfig`.
- `RequestsCsvIO.read(path, validate) -> list[Request]`, `RequestsCsvIO.write(path, requests)`.
- `OutputCsvWriter.write(path, rows, validate)`.

### `src/generator/`
- `RequestGenerator(config: SimulationConfig)`: `generate(duration_s: float = 1800.0, profile: str | None = None, rate_per_min: float | None = None) -> list[Request]`.

### `src/simulator/`
- `Kinematics`: `travel_time(delta_floors, max_speed, accel) -> float`, `braking_distance(velocity, accel) -> float`, `build_segment(...) -> MotionSegment`, `position_and_velocity(start_floor, target_floor, elapsed_s, max_speed, accel) -> tuple[float, float]`, `next_committable_floor(pos, velocity, accel, floor_set, target_floor=None) -> int`.
- `IQueuePolicy` (`FIFOQueuePolicy`, `LOOKQueuePolicy`): `insert(start_floor, queue, src, dst, force_after_first=False) -> list[int]`, `insert_stop(start_floor, queue, stop) -> list[int]`.
- `ElevatorCar(spec: ElevatorSpec, queue_policy: IQueuePolicy)`: `assign_passenger(passenger, now_s)`, `perform_boarding(now_s, rng)`, `position_and_velocity(now_s)`, `next_committable_floor(now_s) -> int`, `to_state(now_s) -> ElevatorState`.
- `SimulationEngine(config, allocator, nominal_weight_kg=75.0)`: priority-queue DES `run(requests, sample_dt_s=None, on_frame=None, state_observer=None) -> SimulationResult`. `FrameSnapshot` carries continuous car states, waiting passenger `(elevator_id, dst)` details, and live incremental KPIs.

### `src/allocators/`
- `IAllocator` (ABC): `queue_policy() -> IQueuePolicy`, `initialize(config)`, `allocate(request, elevator_states) -> Response`, `close()`.
- Shared helpers (`src/allocators/base.py`): `has_capacity`, `match_old_to_new_indices` ($O(S)$ two-pointer subsequence match), `find_src_dst_indices`, `estimate_etas(..., merged_indices)`.
- `FCFSAllocator` (`FIFOQueuePolicy`), `SCANAllocator` (`LOOKQueuePolicy`), `ETDAllocator` (`LOOKQueuePolicy`), `MCTDDSAllocator(nominal_weight_kg=75.0, weight_by_persons=True)` (`LOOKQueuePolicy`).
- `ESP32TcpAllocator`: `__init__(host="elevator-esp32.local", port=5000, timeout_ms=500, fallback_mode="FALLBACK_LOCAL", fallback_allocator=None, nominal_weight_kg=75.0, reconnect_cooldown_s=10.0)` — persistent `TCP_NODELAY` NDJSON client with IPv4-preferred mDNS resolution and circuit-breaker cooldown.

### `src/analytics/` & `src/gui/`
- `MetricsCalculator.compute(output_rows) -> SimulationMetrics` (computes true intermediate stops strictly between `PICKUP` and `DROPOFF`).
- `BenchmarkRunner`: `run_suite(...) -> list[BenchmarkRow]`, `run_multi_seed_suite(..., seeds) -> list[MultiSeedBenchmarkRow]`.
- `SimulationServer` (`src/gui/server.py`): `GET /`, `GET /api/configs`, `POST /api/custom-config` (schema-validated dynamic building builder), `POST /api/benchmark`, `WS /ws/simulate` (pure-observer 1–3 way comparison streaming).

### `esp32/` (Embedded C++)
- **Core Allocator (`MCTDDSCore`)**: Strictly static fixed-size arrays (zero `malloc`/`new`):
  - `MAX_ELEVATORS = 12`, `MAX_FLOORS = 64`, `MAX_QUEUE = 64`.
  - Floor representation (never indexed by raw floor number, supporting negative basements and high-rise floors): `struct FloorSetFixed { bool is_range; int min_floor; int max_floor; int floors[MAX_FLOORS]; int floor_count; bool serves(int floor) const; };`.
  - `MCTDDSCore::init(const ElevatorSpecFixed* specs, int count)`
  - `MCTDDSCore::allocate(const RequestFixed& req, const ElevatorStateFixed* states, int count) const -> ResponseFixed`
- **Transport (`main.cpp`)**: Uses **ArduinoJson v7** (`JsonDocument`, bounded by an `8192 B` RX line buffer with `\n` framing, overflow line-drain guard, and explicit `DeserializationError::NoMemory` handling), `WiFi.setSleep(false)`, `TCP_NODELAY`, mDNS (`elevator-esp32.local`), and `SET_LOOP_TASK_STACK_SIZE(16 * 1024)`.
