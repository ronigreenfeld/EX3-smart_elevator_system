# Software Design Document (DESIGN — HLD & LLD)
**Smart Elevator Destination Dispatch System**

> Defines the system architecture (**Part A: High-Level Design**) and object-oriented implementation blueprint (**Part B: Low-Level Design**), aligned with [SRS.md](SRS.md) and [shared_class_contract.schema.json](../schemas/shared_class_contract.schema.json).

---

# Part A: High-Level Design (HLD)

## 1. Architectural Principles
1. **Simulator–Allocator Decoupling**: The PC simulator is the single source of physical truth (continuous motion, stochastic boarding times, capacity enforcement). Allocators implement a **stateless** `IAllocator` interface (`Request + ElevatorState[] -> Response`), making local Python allocators and remote ESP32 hardware interchangeable with zero state drift.
2. **Contract-First Validation**: All JSON configs, CSV files, and wire payloads are validated against `schemas/shared_class_contract.schema.json` (Draft 2020-12).
3. **Deterministic Reproducibility**: Independent RNG streams seeded from `SimulationConfig.seed` isolate traffic generation from simulator boarding-time sampling.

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

    subgraph CoreSim["3. PC Simulation Engine (Python)"]
        ENGINE["SimulationEngine"]
        KIN["Kinematics & Commit-Point Physics"]
        CAR["ElevatorCar State Machines"]
        EXPORTER["OutputCsvWriter (OutputCsvRow)"]
        ENGINE --> KIN
        ENGINE --> CAR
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
        WIFI["TCP NDJSON Server"]
        ESPCORE["MCT-DDS Core (Static Memory)"]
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
    loop Every tick dt (time_s)
        REQ-->>SIM: Request(request_id, time_s, src, dst)
        SIM->>CAR: to_state(time_s) [floor = f_commit]
        CAR-->>SIM: ElevatorState[]
        SIM->>ALG: allocate(Request, ElevatorState[])
        ALG-->>SIM: Response(request_id, elevator_id)
        SIM->>CAR: assign_passenger(elevator_id, Passenger)
        SIM->>OUT: record(ASSIGN, floor=src, time_s)
        SIM->>CAR: step(dt, time_s)
        CAR-->>SIM: PICKUP / DROPOFF events
        SIM->>OUT: record(PICKUP/DROPOFF)
    end
```

### 3.2 PC ↔ ESP32 Protocol (Stateless NDJSON over TCP)
1. **Startup (`INIT`)**: PC sends static elevator specs (`id`, `floors`, capacities, kinematics, door timings, `boarding_time_s.mean`). ESP32 replies `{"status":"OK"}\n`.
2. **Per-Call (`ALLOCATE`)**: PC sends `{"type":"ALLOCATE","request":<Request>,"elevator_states":[<ElevatorState>,...]}\n`. ESP32 replies `<Response>\n` (`{"request_id":"...","elevator_id":"..."}\n`).
3. **Resilience (`timeout_ms = 500`)**:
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
├── esp32/                      # C++ Arduino/PlatformIO firmware
└── tests/                      # pytest suite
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

    class IAllocator {
        <<interface>>
        +initialize(config: SimulationConfig) None
        +allocate(request: Request, elevator_states: list~ElevatorState~) Response
        +close() None
    }

    class MCTDDSAllocator {
        +nominal_weight_kg: float
        +insert_look(start_floor: int, queue: list~int~, src: int, dst: int, force_after_first: bool) list~int~
        +estimate_etas(spec: ElevatorSpec, start_floor: int, start_time_s: float, queue: list~int~) list~float~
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
        +position: float
        +velocity: float
        +status: CarStatus
        +queue: list~int~
        +onboard: list~Passenger~
        +waiting_assigned: list~Passenger~
        +assign_passenger(passenger: Passenger) None
        +step(dt_s: float, now_s: float, rng: Random) list~OutputCsvRow~
        +next_committable_floor() int
        +to_state(now_s: float) ElevatorState
    }

    class SimulationEngine {
        +config: SimulationConfig
        +allocator: IAllocator
        +dt_s: float
        +nominal_weight_kg: float
        +run(requests: list~Request~, on_tick: Callable | None) SimulationResult
    }

    SimulationConfig *-- BuildingSpec
    BuildingSpec *-- FloorSet
    BuildingSpec *-- ElevatorSpec
    ElevatorSpec *-- FloorSet
    ElevatorSpec *-- BoardingTimeSpec
    IAllocator <|.. FCFSAllocator
    IAllocator <|.. SCANAllocator
    IAllocator <|.. ETDAllocator
    IAllocator <|.. MCTDDSAllocator
    IAllocator <|.. ESP32TcpAllocator
    ESP32TcpAllocator o-- IAllocator : fallback
    SimulationEngine *-- ElevatorCar
    SimulationEngine --> IAllocator
    SimulationEngine --> SimulationConfig
```

## 6. `ElevatorCar` State Machine

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> MOVING : queue non-empty & next_stop != floor
    IDLE --> DOOR_OPENING : queue non-empty & next_stop == floor
    MOVING --> DOOR_OPENING : reached next_stop (v == 0)
    DOOR_OPENING --> BOARDING : elapsed >= door_open_s
    BOARDING --> DOOR_CLOSING : alighting & boarding complete
    DOOR_CLOSING --> IDLE : elapsed >= door_close_s & queue empty
    DOOR_CLOSING --> MOVING : elapsed >= door_close_s & queue non-empty
```

**Boarding Rules**:
1. Alight all `onboard` passengers with `dst == current_floor` first (emit `DROPOFF`, release `persons` & `load_kg`).
2. Board `waiting_assigned` passengers with `src == current_floor` in FIFO order while `persons + 1 <= max_persons` and `load_kg + weight_kg <= max_weight_kg` (emit `PICKUP`, accumulate sampled `boarding_time_s`).
3. Any waiting passenger blocked by capacity remains in `waiting_assigned`, and `src` is re-queued for the car's next visit.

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
- `Kinematics`: `travel_time(delta_floors, max_speed, accel) -> float`, `braking_distance(velocity, accel) -> float`, `next_committable_floor(pos, velocity, accel, floor_set, target_floor=None) -> int`.
- `ElevatorCar(spec: ElevatorSpec)`: `assign_passenger(passenger)`, `step(dt_s, now_s, rng) -> list[OutputCsvRow]`, `next_committable_floor() -> int`, `to_state(now_s) -> ElevatorState`.
- `SimulationEngine(config, allocator, dt_s=0.1, nominal_weight_kg=75.0)`: `run(requests, on_tick=None) -> SimulationResult`.

### `src/allocators/`
- `IAllocator` (ABC): `initialize(config)`, `allocate(request, elevator_states) -> Response`, `close()`.
- `FCFSAllocator`, `SCANAllocator`, `ETDAllocator`, `MCTDDSAllocator(nominal_weight_kg=75.0)`.
- `ESP32TcpAllocator(host, port=5000, timeout_ms=500, fallback_mode="FALLBACK_LOCAL", fallback_allocator=None)`.

### `src/analytics/` & `src/gui/`
- `MetricsCalculator.compute(output_rows) -> SimulationMetrics`.
- `BenchmarkRunner.run_suite(config_paths, allocators, duration_s) -> list[BenchmarkRow]`.
- `SimulationServer`: `GET /`, `GET /api/configs`, `POST /api/benchmark`, `WS /ws/simulate`.

### `esp32/` (Embedded C++)
- Static bounds (`MAX_ELEVATORS = 12`, `MAX_FLOORS = 64`, `MAX_QUEUE = 64`), zero heap allocation.
- `MCTDDSCore::init(const ElevatorSpecFixed* specs, int count)`
- `MCTDDSCore::allocate(const RequestFixed& req, const ElevatorStateFixed* states, int count) const -> ResponseFixed`
- `TcpJsonServer`: NDJSON parser/serializer using `StaticJsonDocument`.
