# Software Requirements Specification & Statement of Work (SRS & SoW)
**Smart Elevator Destination Dispatch System**

> **Single Source of Truth**: All configuration files, CSV logs, and allocator/network messages strictly conform to [shared_class_contract.schema.json](../schemas/shared_class_contract.schema.json) (JSON Schema Draft 2020-12, `additionalProperties: false`).

---

## Part A: Statement of Work (SoW)

### 1.1 Scope
Design, implement, verify, and benchmark an end-to-end **Online Destination Dispatch System (DDS)** for multi-story buildings.

- **In-Scope**:
  - Formal optimization specification, architecture (`HLD`), detailed design (`LLD`), and test strategy.
  - Strict Draft 2020-12 JSON Schema validation for all system contracts.
  - Deterministic, seeded request generator (`RequestGenerator`) driven by `SimulationConfig`.
  - Physics-based building/elevator simulator with `OutputCsvRow` export.
  - Stateless smart allocator (`MCT-DDS`) and three baselines (`FCFS`, `SCAN`, `ETD`).
  - Real-time local Web GUI (`FastAPI` + `WebSocket` + `HTML5 Canvas`) with side-by-side comparison.
  - Automated verification suite (contract, unit, invariants, stress, benchmarks, ablation).
- **Optional Hardware Extension**:
  - Stateless C++ port of `MCT-DDS` on an **ESP32** microcontroller communicating with the PC simulator over Wi-Fi TCP (NDJSON), with Hardware-in-the-Loop (HIL) parity tests.
- **Out-of-Scope**:
  - Non-schema telemetry extensions (e.g., vibration/fault sensors or per-request passenger weight fields).
  - Offline or ML/RL dispatchers requiring per-building retraining.

### 1.2 Technology Stack
| Layer | Technology | Rationale |
|-------|------------|-----------|
| Simulator, Generator, Tests | Python 3.11+ (`pytest`, `jsonschema`) | Rapid iteration, native Draft 2020-12 validation, strong analytics/testing |
| Visualization GUI | FastAPI + WebSocket + HTML5 Canvas | Smooth real-time rendering, zero heavy desktop dependencies |
| Embedded Controller | ESP32 (C++ / Arduino-ESP32), Wi-Fi TCP | Deterministic sub-millisecond execution, reliable local networking |

### 1.3 Milestones
1. **M1 — Specification & Design**: Finalize `SRS.md`, `DESIGN.md`, `TESTING.md`; initialize repository.
2. **M2 — Domain & Contracts**: Data models, `ContractValidator`, sample configs, `RequestGenerator`.
3. **M3 — Simulator & Baselines**: Kinematics engine, `ElevatorCar`, `OutputCsvRow` writer, `FCFS`/`SCAN`/`ETD`, invariant tests.
4. **M4 — Smart Allocator & Benchmarks**: `MCT-DDS`, benchmark suite, ablation study.
5. **M5 — Web GUI**: Real-time canvas visualization, live telemetry, side-by-side comparison.
6. **M6 — ESP32 Firmware & HIL**: C++ `MCT-DDS` TCP server, timeout/fallback handling, parity tests.
7. **M7 — Analysis**: Publish quantitative report in `docs/RESULTS.md`.

---

## Part B: Optimization Problem Formulation

### 2.1 System Model (Aligned 1:1 with `SimulationConfig`)
A simulation instance is defined solely by `SimulationConfig = {seed, building}`:
- **Building Floors (`building.floors`)**: Discrete floor set $F \subset \mathbb{Z}$, specified either as a contiguous range `{"min": a, "max": b}` or a unique integer list `[f_1, f_2, ...]`.
- **Metadata (`building.metadata`, optional)**: `building_type` (`office | residential | hotel | hospital | mixed`), `lobby_floor`, `occupants`, `timezone`, `notes`.
- **Elevators (`building.elevators`)**: Non-empty set $E = \{e_1, \dots, e_M\}$. Each car $e \in E$ specifies:
  - Unique string `id`, served floor subset `floors` ($F_e \subseteq F$, supporting local/express zoning), and `initial_floor` $\in F_e$.
  - Hard capacities: `max_persons` ($C_e \ge 1$) and `max_weight_kg` ($W_e > 0$).
  - Door timings: `door_open_s` ($t^{\text{open}}_e \ge 0$), `door_close_s` ($t^{\text{close}}_e \ge 0$).
  - Kinematics: `max_speed_floors_per_s` ($v_e > 0$), `acceleration_floors_per_s2` ($a_e > 0$).
  - Per-passenger transfer time: `boarding_time_s = {mean, std, min}`. Sampled in the simulator using a seeded RNG:
    $$t_{\text{board}} = \max\big(b^{\min}_e,\; \mathcal{N}(\mu_e, \sigma_e^2)\big)$$
    Allocators use the deterministic mean $\mu_e$ for ETA estimation.
  - **Nominal Passenger Weight**: Since `Request` has no weight field, both simulator and allocator use a documented physical constant $w_{\text{pax}} = 75.0\text{ kg}$ per passenger.
- **Real-Time State (`ElevatorState`)**: `{elevator_id, time_s, floor, queue, persons, load_kg}`.

### 2.2 Kinematics & Commit-Point Physics
For a stop-to-stop trip of distance $\Delta f = |f_b - f_a| > 0$, let the critical distance to reach $v_e$ and decelerate to rest be $d_{\text{crit},e} = \frac{v_e^2}{a_e}$. Exact travel time:
$$
\tau_e(\Delta f) =
\begin{cases}
2 \sqrt{\dfrac{\Delta f}{a_e}} & \text{if } \Delta f < d_{\text{crit},e} \quad (\text{triangular profile}) \\[10pt]
\dfrac{\Delta f}{v_e} + \dfrac{v_e}{a_e} & \text{if } \Delta f \ge d_{\text{crit},e} \quad (\text{trapezoidal profile})
\end{cases}
$$
Dwell time for $k$ boarding/alighting operations at a stop:
$$D_e(k) = t^{\text{open}}_e + \sum_{j=1}^{k} t_{\text{board},j} + t^{\text{close}}_e$$

**Next Committable Floor ($f_{\text{commit}}$)**:
For a moving car at continuous position $y_e(t)$ and velocity $v(t)$, minimum braking distance is $d_{\text{brake}}(v) = \frac{v^2}{2 a_e}$:
- $v = 0 \implies f_{\text{commit}} = \text{round}(y_e(t))$.
- $v > 0 \implies f_{\text{commit}} = \text{nearest floor} \in F_e \text{ at or above } y_e(t) + d_{\text{brake}}(v)$ (clamped to next scheduled stop).
- $v < 0 \implies f_{\text{commit}} = \text{nearest floor} \in F_e \text{ at or below } y_e(t) - d_{\text{brake}}(|v|)$ (clamped to next scheduled stop).

**Contract Rule**: `ElevatorState.floor` (integer) always reports $f_{\text{commit}}$. Stops cannot be inserted ahead of $f_{\text{commit}}$ in the current travel direction.

### 2.3 Online Request Stream, Objective, and Constraints
- **Online Stream**: $\mathcal{R} = \{r_1, \dots, r_N\}$ with $r_i = (\text{request\_id}_i, \text{time\_s}_i, \text{src}_i, \text{dst}_i)$, non-decreasing `time_s`, $\text{src}_i \ne \text{dst}_i$. No lookahead into future calls (**Online Causality**).
- **Per-Request Metrics**:
  - Waiting Time: $WT_i = t^{\text{PICKUP}}_i - t^{\text{ASSIGN}}_i$
  - Ride Time: $TT_i = t^{\text{DROPOFF}}_i - t^{\text{PICKUP}}_i$
  - **Total Time-to-Destination (TTD)**: $TTD_i = WT_i + TT_i = t^{\text{DROPOFF}}_i - t^{\text{ASSIGN}}_i$
- **Primary Objective**:
  $$\min \; J = \frac{1}{N} \sum_{i=1}^{N} TTD_i$$
- **Secondary KPIs**: `Avg WT`, `P95 WT`, `Max WT`, `Avg Ride Time`, `Stops/Passenger`, total floors traveled.
- **Hard Constraints**:
  1. Floor eligibility: $\text{src}_i \in F_e \land \text{dst}_i \in F_e$.
  2. Physical capacity at every instant: $\text{persons}_e(t) \le \text{max\_persons}_e \land \text{load\_kg}_e(t) \le \text{max\_weight\_kg}_e$.
  3. Irrevocable online assignment (`Response`).
  4. Causal ordering: $t^{\text{ASSIGN}}_i \le t^{\text{PICKUP}}_i < t^{\text{DROPOFF}}_i$.
  5. Full determinism for a given `seed`.

---

## Part C: Functional & Non-Functional Requirements

### 3.1 Functional Requirements
- **FR-1 (Schema Validation)**: Validate all `SimulationConfig`, `RequestsCsvRow`, `ElevatorState`, `Response`, and `OutputCsvRow` instances against `schemas/shared_class_contract.schema.json`.
- **FR-2 (Traffic Generator)**: Generate deterministic `requests.csv` (`request_id,time_s,src,dst`) from `SimulationConfig`, guaranteeing `src != dst` and at least one eligible elevator per request.
- **FR-3 (Stateless Allocation)**: Provide `MCT-DDS` and baselines (`FCFS`, `SCAN`, `ETD`) behind a uniform stateless `IAllocator` interface (`Request + ElevatorState[] -> Response`).
- **FR-4 (Physics Simulation & Output)**: Simulate building/elevator dynamics and export `output.csv` (`request_id,time_s,src,dst,elevator_id,event,floor`) with exactly 3 events per request (`ASSIGN`, `PICKUP`, `DROPOFF`).
- **FR-5 (Full-Car Safety)**: If an assigned car arrives at `src` physically full, the waiting passenger stays queued for that car's next visit—zero lost passengers and zero capacity violations.
- **FR-6 (Web GUI)**: Render shafts, served floor ranges, continuous car motion, doors, load meters, color-coded floor queues, playback controls, side-by-side comparison, and live KPIs.
- **FR-7 (ESP32 Remote Allocator)**: Support offloading `allocate()` to an ESP32 over Wi-Fi TCP (NDJSON) with configurable `timeout_ms` (default `500 ms`) and fallback modes (`FALLBACK_LOCAL` | `STRICT`).

### 3.2 Non-Functional Requirements
- **NFR-1 (Latency)**: Single allocation $< 10\text{ ms}$ in Python, $< 0.5\text{ ms}$ on ESP32.
- **NFR-2 (Embedded Footprint)**: `MCTDDSCore` (the allocation algorithm) uses strictly static fixed-size arrays (zero `malloc`/`new`, $< 16\text{ KB}$ RAM). The ESP32 TCP/JSON transport layer uses ArduinoJson v7 (`JsonDocument`) with a bounded `8192 B` RX line buffer and explicit `DeserializationError::NoMemory` handling.
- **NFR-3 (Zero State Drift)**: Allocators hold no mutable simulation state; every call receives a fresh `ElevatorState[]` snapshot.
- **NFR-4 (Determinism)**: Identical `seed` + inputs produce byte-identical `output.csv`.
- **NFR-5 (Contract Purity)**: Non-schema runtime options (algorithm, duration, traffic profile, ESP32 host/port/timeout/fallback) are passed exclusively via CLI flags.

---

## Part D: Allocation Algorithm (`MCT-DDS`)

`MCT-DDS` (**Marginal Cost Time — Destination Dispatch System**) is strictly stateless, hyperparameter-free, and operates exclusively on `Request`, `ElevatorState[]`, and static `ElevatorSpec` data ($O(M \cdot S)$ per call):

1. **Eligibility Filter**: $E_{\text{elig}} = \{e \in E : \text{src} \in F_e \land \text{dst} \in F_e\}$.
2. **Capacity Partitioning**:
   - $\text{has\_capacity}(e) \iff (\text{persons}_e + 1 \le \text{max\_persons}_e) \land (\text{load\_kg}_e + w_{\text{pax}} \le \text{max\_weight\_kg}_e)$.
   - If $E_{\text{avail}} = \{e \in E_{\text{elig}} : \text{has\_capacity}(e)\} \ne \emptyset$: evaluate $E_{\text{avail}}$ only.
   - **All-Full Edge Case ($E_{\text{avail}} = \emptyset$)**: evaluate all $e \in E_{\text{elig}}$ with `src` constrained to be inserted **after at least one existing stop** in `queue` (where dropoffs free capacity).
3. **Virtual LOOK Insertion**: Insert `(src, dst)` into a copy of `queue` starting from `floor` ($f_{\text{commit}}$) in directional LOOK order, merging duplicate stops in the same sweep (0 added stops when co-located).
4. **Exact Marginal Cost Scoring**: Using $\tau_e(\Delta f)$ and expected dwell $\hat{D}_e = t^{\text{open}}_e + \mu_e + t^{\text{close}}_e$ (or $+\mu_e$ for a merged stop):
   - New passenger TTD: $T_{\text{new}}(e) = \text{ETA}^{\text{after}}(\text{dst}) - \text{time\_s}$.
   - Passenger-weighted marginal delay on existing stops (using `persons` from `ElevatorState`, guarded against $|Q^{\text{before}}_e| = 0$):
     $$
     \Delta T_{\text{existing}}(e) =
     \begin{cases}
     0 & \text{if } |Q^{\text{before}}_e| = 0 \\[6pt]
     \displaystyle\sum_{k \in Q^{\text{before}}_e} \max\!\left(1,\; \frac{\text{persons}_e}{|Q^{\text{before}}_e|}\right) \cdot \big(\text{ETA}^{\text{after}}_k - \text{ETA}^{\text{before}}_k\big) & \text{if } |Q^{\text{before}}_e| > 0
     \end{cases}
     $$
   - Total score: $\text{Score}(e, r) = T_{\text{new}}(e) + \Delta T_{\text{existing}}(e)$.
5. **Selection & Deterministic Tie-Breaking**: $e^* = \arg\min_e \text{Score}(e, r)$; tie-break by shorter `len(queue)` → smaller $|f_{\text{commit}} - \text{src}|$ → lexicographical `elevator_id`.

*Optional Extensions (Disabled by Default)*: Soft Up-Peak sectoring and idle lobby return are excluded from the core algorithm and will only be considered if ablation benchmarks demonstrate measurable gains.
