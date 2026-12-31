# Testing & Verification Strategy
**Smart Elevator Destination Dispatch System**

Verification is structured across seven automated layers to guarantee schema compliance, physical correctness, quantitative allocator superiority, GUI streaming integrity, and optional hardware parity.

---

## 1. Test Pyramid

| Layer | Location | Objective | Execution |
|-------|----------|-----------|-----------|
| **1. Contract Tests** | `tests/test_contract.py` | Strict JSON Schema Draft 2020-12 validation | Every commit |
| **2. Unit Tests** | `tests/test_unit_*.py` | Domain models, generator, kinematics, LOOK/FIFO policies, `MCT-DDS` | Every commit |
| **3. Invariant Tests** | `tests/test_invariants.py` | Universal physical & logical laws across all allocators & configs | Every commit |
| **4. Stress & Edge Tests** | `tests/test_stress.py` | Express zoning, basements, non-contiguous floors, 100-call burst, weight caps | Pre-merge |
| **5. Benchmarks & Ablation** | `tests/test_benchmarks.py` | Quantitative comparison (`FCFS`, `SCAN`, `ETD`, `MCT-DDS`) & FCFS regression | M4 / M7 |
| **6. Web GUI API / WS** | `tests/test_gui_api.py` | REST endpoints, custom building schema validation, 3-way WS streaming | Every commit |
| **7. ESP32 HIL** | `tests/test_esp32_hil.py` | Bit-exact PC vs. ESP32 decision parity + timeout/fallback/circuit-breaker | Every commit (live HW via `ESP32_HOST`) |

---

## 2. Verification Matrix

### 2.1 Contract Validation
- Validate every `configs/*.json` against `#/$defs/SimulationConfig` (including rejection of extra keys via `additionalProperties: false`).
- Validate every generated `RequestsCsvRow`, emitted `ElevatorState` (integer `floor`), `Response`, and `OutputCsvRow` against `schemas/shared_class_contract.schema.json`.

### 2.2 Unit Tests
- **Kinematics**: Exact triangular ($\Delta f < v^2/a$) vs. trapezoidal ($\Delta f \ge v^2/a$) travel times; `next_committable_floor` under upward, downward, and stationary states.
- **FloorSet**: Contiguous ranges, non-contiguous lists, negative basement floors, invalid input rejection.
- **RequestGenerator**: Seed determinism, `src != dst`, guaranteed elevator eligibility per request.
- **MCT-DDS**: Duplicate stop merging (0 added stops), `persons`-weighted marginal delay scaling, and all-full deferred-insertion rule.

### 2.3 Simulation Invariants (Verified on Every Allocator)
1. **Passenger Conservation**: Every input `request_id` yields **exactly 3** output rows: `ASSIGN`, `PICKUP`, `DROPOFF`.
2. **Causal & Spatial Consistency**: Same `elevator_id` across all 3 rows; $t_{\text{ASSIGN}} \le t_{\text{PICKUP}} < t_{\text{DROPOFF}}$; `floor == src` at `ASSIGN` and `PICKUP`; `floor == dst` at `DROPOFF`; `src, dst ∈ F_e`.
3. **Hard Capacity & Non-Negativity**: `0 <= persons <= max_persons` and `0.0 <= load_kg <= max_weight_kg` at every event (catches double-dropoff and overflow bugs).
4. **Determinism**: Identical `seed` + `requests.csv` produce byte-identical `output.csv`.

### 2.4 Edge-Case & Stress Scenarios
- **Express / Zoned Tower**: Local cars `[0..10]`, express cars `[0, 11..20]` — zero invalid allocations.
- **Non-Contiguous & Negative Floors**: `[-3, -2, -1, 0, 1, 2, 4, 5]`.
- **Saturation Burst**: 100 lobby calls within 10 seconds — verifies waiting-passenger retry without loss or capacity breach.
- **Weight-Bound Car**: `max_persons = 10`, `max_weight_kg = 300` (caps at 4 passengers of `75 kg`).

### 2.5 Benchmarks, Latency (`NFR-1`) & Ablation
- Evaluate `FCFS`, `SCAN`, `ETD`, and `MCT-DDS` across 5 scenarios: `Office Up-Peak`, `Office Down-Peak`, `Office Inter-Floor`, `Express Mixed`, and `Hospital Held-Out` (heterogeneous unseen fleet).
- Track `Total TTD`, `Avg TTD`, `Avg WT`, `P95 WT`, `Max WT`, `Avg Ride`, `Stops/Passenger`, and per-call `allocate()` latency (`avg_alloc_ms < 10 ms` per `NFR-1`).
- Run controlled **Ablation Study** comparing `persons`-weighted marginal delay vs. uniform $n_k = 1$, and evaluating any optional extension (e.g., Up-Peak sectoring) before inclusion.

### 2.6 ESP32 HIL & Resilience
- **Parity (`STRICT` mode)**: Run identical scenarios against local `MCT-DDS` and `ESP32TcpAllocator`; assert 100% identical `Response` decisions and latency within budget.
- **Fault Injection**: Simulate TCP timeout / disconnect; assert `FALLBACK_LOCAL` completes cleanly with `fallback_count > 0`, while `STRICT` raises `ESP32CommunicationError`.

---

## 3. Requirements Traceability Matrix (`SRS.md` → `tests/`)

| Requirement | Description | Verified By |
|-------------|-------------|-------------|
| **FR-1** | Strict Draft 2020-12 JSON Schema & CSV contract validation | `tests/test_contract.py`, `tests/test_invariants.py` |
| **FR-2** | Deterministic, serviceable `RequestGenerator` from `SimulationConfig` | `tests/test_unit_domain_and_generator.py` |
| **FR-3** | Stateless `IAllocator` (`MCT-DDS`, `FCFS`, `SCAN`, `ETD`) | `tests/test_unit_mct_dds.py`, `tests/test_benchmarks.py` |
| **FR-4** | Analytical DES simulation & `OutputCsvRow` export (`ASSIGN`/`PICKUP`/`DROPOFF`) | `tests/test_unit_simulator.py`, `tests/test_invariants.py` |
| **FR-5** | Full-car safety (zero lost passengers, zero capacity breach, no door loop) | `tests/test_stress.py`, `tests/test_invariants.py` |
| **FR-6** | Pure-observer Web GUI (REST, 3-way WS streaming, Custom Building) | `tests/test_gui_api.py` |
| **FR-7** | ESP32 remote allocator with timeout, fallback & circuit breaker | `tests/test_esp32_hil.py` (mock TCP + live `ESP32_HOST` HIL) |
| **NFR-1** | Real-time allocation latency (`< 10 ms` Python, `< 0.5 ms` ESP32) | `tests/test_benchmarks.py` (`avg_alloc_ms`, `max_alloc_ms`) |
| **NFR-2** | Static-memory `MCTDDSCore` on ESP32 (zero heap in core) | `esp32/include/mct_dds_core.h`, `esp32/test_pc_parity/parity_runner.cpp`, live ESP32-S3-Zero HIL |
| **NFR-3** | Stateless `ElevatorState[]` contract (zero state drift) | `tests/test_contract.py`, `tests/test_unit_mct_dds.py` |
| **NFR-4** | Byte-exact determinism for identical `seed` + inputs | `tests/test_invariants.py` |
| **NFR-5** | Schema purity (non-schema options passed via CLI only) | `tests/test_contract.py` (`additionalProperties: false`) |
