# Testing & Verification Strategy
**Smart Elevator Destination Dispatch System**

Verification is structured across six automated layers to guarantee schema compliance, physical correctness, quantitative allocator superiority, and hardware parity.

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
| **7. ESP32 HIL *(Optional)*** | `tests/test_esp32_hil.py` | Bit-exact PC vs. ESP32 decision parity + timeout/fallback handling | M6 |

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

### 2.5 Benchmarks & Ablation
- Evaluate `FCFS`, `SCAN`, `ETD`, and `MCT-DDS` across 4 profiles: `Office Up-Peak`, `Office Down-Peak`, `Inter-Floor`, and `Mixed Express Tower`.
- Track `Avg TTD`, `Avg WT`, `P95 WT`, `Max WT`, `Avg Ride`, and `Stops/Passenger`.
- Run controlled **Ablation Study** comparing `persons`-weighted marginal delay vs. uniform $n_k = 1$, and evaluating any optional extension (e.g., Up-Peak sectoring) before inclusion.

### 2.6 ESP32 HIL & Resilience
- **Parity (`STRICT` mode)**: Run identical scenarios against local `MCT-DDS` and `ESP32TcpAllocator`; assert 100% identical `Response` decisions and latency within budget.
- **Fault Injection**: Simulate TCP timeout / disconnect; assert `FALLBACK_LOCAL` completes cleanly with `fallback_count > 0`, while `STRICT` raises `ESP32CommunicationError`.
