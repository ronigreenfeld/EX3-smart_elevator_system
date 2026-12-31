# Smart Elevator Destination Dispatch System

End-to-end real-time **Destination Dispatch System (DDS)** for multi-story buildings. Passengers specify their target floor prior to boarding, enabling online stateless car allocation (`MCT-DDS`) that minimizes total time-to-destination while cutting intermediate stops in half.

![Smart Elevator DDS — 3-Way Algorithm Race](docs/assets/demo.gif)

---

## Highlights

- **Stateless Marginal-Cost Allocator (`MCT-DDS`)**: Reduces average Time-to-Destination by **40.2% vs. SCAN** and **21.9% vs. selfish ETD** under Up-Peak traffic, while cutting intermediate stops per passenger by **40%–57%** across all tested regimes (5-seed benchmarks).
- **Analytical Discrete-Event Simulator (DES)**: Exact triangular/trapezoidal kinematics, braking commit-point (`Next Committable Floor`), stochastic `boarding_time_s` sampling, hard person & weight capacity enforcement, and local/express floor zoning.
- **Strict JSON Schema Compliance**: 100% aligned with Draft 2020-12 contract ([schemas/shared_class_contract.schema.json](schemas/shared_class_contract.schema.json)) across `SimulationConfig`, `RequestsCsvRow`, `ElevatorState`, `Response`, and `OutputCsvRow`.
- **Interactive Bilingual Web GUI (EN / עברית)**: Pure-observer FastAPI + WebSocket + HTML5 Canvas visualizer featuring a **3-way algorithm race**, live progress bars, destination-badged waiting queues, live incremental KPIs, hover tooltips, quick presets, and a dynamic **Custom Building Builder + JSON Export**.
- **Comprehensive Test Suite**: 71 automated `pytest` tests covering JSON Schema contracts, unit physics, simulation invariants, saturation stress, multi-seed benchmarks, and Web GUI API/WebSocket streaming.

---

## Simulator & Visualizer

- **Analytical DES Simulator**: Models multi-story buildings with heterogeneous or zoned elevator fleets (local/express ranges, negative basement floors, non-contiguous floor lists). Each trip uses exact triangular/trapezoidal velocity profiles, braking commit-point physics (`Next Committable Floor`), seeded stochastic boarding times (`boarding_time_s`), and hard person/weight capacity limits.
- **Live 3-Way Web Visualizer**: Streams pure `FrameSnapshot` telemetry over WebSocket (`FastAPI` + `HTML5 Canvas`) with zero simulation logic on the client. Displays real-time elevator motion, door-wing opening/boarding states, express skip zones, destination-numbered waiting passengers colored by assigned car, live race progress bars, incremental KPIs, and an interactive Custom Building builder with JSON export.

---

## Quickstart

### 1. Install Dependencies
```bash
pip install -e ".[dev]"
```

### 2. Run the Full Test Suite
```bash
python -m pytest
```
Expected output: **`75 passed`** (contract validation, unit physics, simulation invariants, saturation stress, multi-seed benchmarks & latency, CLI tools, and Web GUI API/WebSocket tests).

### 3. Launch the Interactive Web GUI
```bash
python -m src.cli gui
```
Open **http://127.0.0.1:8000** in your browser (supports English & Hebrew toggle, 3-way race presets, keyboard shortcuts `Space` / `←` `→` / `R`, and Custom Building JSON export).

### 4. CLI Workflows
```bash
# Validate any SimulationConfig JSON against the Draft 2020-12 contract
python -m src.cli validate configs/office_20f_4e.json

# Generate deterministic requests.csv from a SimulationConfig JSON
python -m src.cli generate --config configs/office_20f_4e.json --output outputs/requests.csv --profile up_peak --duration 600

# Run a simulation and export OutputCsvRow CSV
python -m src.cli simulate --config configs/office_20f_4e.json --requests outputs/requests.csv --output outputs/output.csv --algorithm mct_dds

# Validate and score any OutputCsvRow CSV (Total TTD, Avg TTD, WT, P95, Stops/Pax)
python -m src.cli score outputs/output.csv

# Run the 5-seed multi-scenario benchmark & ablation suite
python -m src.cli benchmark --duration 900 --seeds 42,101,202,303,404
```

### 5. Worked Example (Contract End-to-End)

Input [configs/example_small.csv](configs/example_small.csv) (`RequestsCsvRow`):
```csv
request_id,time_s,src,dst
R0001,0.000,0,12
R0002,1.200,0,12
R0003,2.500,10,0
```

Run:
```bash
python -m src.cli simulate --config configs/office_20f_4e.json --requests configs/example_small.csv --output outputs/example_output.csv --algorithm mct_dds
python -m src.cli score outputs/example_output.csv
```

Exact produced `output.csv` (`OutputCsvRow`):
```csv
request_id,time_s,src,dst,elevator_id,event,floor
R0001,0.000,0,12,E1,ASSIGN,0
R0002,1.200,0,12,E2,ASSIGN,0
R0001,2.000,0,12,E1,PICKUP,0
R0003,2.500,10,0,E3,ASSIGN,10
R0003,4.500,10,0,E3,PICKUP,10
R0002,7.700,0,12,E2,PICKUP,0
R0001,15.664,0,12,E1,DROPOFF,12
R0003,16.720,10,0,E3,DROPOFF,0
R0002,20.417,0,12,E2,DROPOFF,12
```

---

## Benchmark Results & Conclusions

Evaluated over **5 independent seeds** (`42, 101, 202, 303, 404`, `900 s` per run) across four traffic regimes (`MCT-DDS` vs. `FCFS`, `SCAN`, and selfish `ETD`):

| Scenario | MCT-DDS Avg TTD | vs. FCFS | vs. SCAN | vs. ETD | Intermediate Stops/Pax (vs. SCAN) |
|----------|-----------------|----------|----------|---------|-----------------------------------|
| **Office Up-Peak** | **56.75 ± 3.07 s** | -89.3% | **-40.2%** | **-21.9%** | **1.79** (-51.1%) |
| **Office Down-Peak** | **54.58 ± 2.41 s** | -83.2% | **-38.5%** | **-17.7%** | **1.57** (-50.3%) |
| **Office Inter-Floor** | **58.67 ± 5.55 s** | -77.3% | **-4.3%** | **-5.0%** | **1.33** (-56.8%) |
| **Express Mixed** | **43.78 ± 2.70 s** | -73.3% | **-3.3%** | **-2.3%** | **1.05** (-40.7%) |
| **Hospital (Held-Out)** | **66.51 ± 5.59 s** | -74.6% | **-6.0%** | **-15.0%** | **1.54** (-52.6%) |

**Key Takeaways**:
- **Marginal cost dominates selfish dispatch**: Accounting for external delay imposed on existing stops ($\Delta T_{\text{existing}}$) cuts total time-to-destination by up to **21.9%** over `ETD` and **40.2%** over `SCAN`, while slashing intermediate stops per passenger by **40%–57%**.
- **Low variance & bounded tail latency**: Under peak load, `MCT-DDS` cuts TTD standard deviation by **7×–9×** and reduces worst-case wait times (`Max WT`) by **65%–68%** compared to `SCAN`.
- **Stateless & embedded-ready**: Operating strictly on `Request + ElevatorState[]` with an $O(S)$ two-pointer subsequence match eliminates state drift and enables direct C++ portability to ESP32.

See [docs/RESULTS.md](docs/RESULTS.md) for the complete 5-seed `mean ± std` tables, ablation analysis (`persons`-weighted vs. uniform), and trade-off discussion.

---

## Documentation

| Document | Scope |
|----------|-------|
| [docs/SRS.md](docs/SRS.md) | Statement of Work, optimization problem formulation, kinematics, FR/NFRs, and `MCT-DDS` algorithm specification |
| [docs/DESIGN.md](docs/DESIGN.md) | Software Design Document — **Part A: High-Level Design (HLD)** & **Part B: Low-Level Design (LLD)** |
| [docs/TESTING.md](docs/TESTING.md) | 6-layer verification strategy (Contract, Unit, Invariants, Stress, Benchmarks & Ablation, HIL) |
| [docs/RESULTS.md](docs/RESULTS.md) | 5-seed quantitative benchmark results, ablation analysis, trade-offs, and conclusions |
| [schemas/shared_class_contract.schema.json](schemas/shared_class_contract.schema.json) | Authoritative Draft 2020-12 JSON Schema contract |

---

## Repository Layout

```text
├── README.md
├── pyproject.toml
├── schemas/
│   └── shared_class_contract.schema.json
├── docs/
│   ├── SRS.md                  # SoW + Requirements + Optimization & Algorithm Spec
│   ├── DESIGN.md               # HLD + LLD
│   ├── TESTING.md              # Verification & Test Strategy
│   └── RESULTS.md              # 5-Seed Benchmarks, Ablation & Conclusions
├── configs/                    # Sample schema-valid SimulationConfig JSONs & example CSV
│   ├── office_20f_4e.json
│   ├── express_tower_20f_4e.json
│   ├── residential_basement_10f_2e.json
│   ├── hospital_16f_4e.json    # Held-out heterogeneous evaluation building
│   └── example_small.csv       # 3-request worked example input
├── src/
│   ├── models/                 # Schema-aligned immutable domain models
│   ├── io/                     # Draft 2020-12 ContractValidator, JSON/CSV I/O
│   ├── generator/              # Seeded Poisson RequestGenerator
│   ├── simulator/              # Kinematics, IQueuePolicy, ElevatorCar, DES SimulationEngine
│   ├── allocators/             # IAllocator, FCFS, SCAN, ETD, MCT-DDS
│   ├── analytics/              # MetricsCalculator, Multi-Seed BenchmarkRunner
│   ├── gui/                    # FastAPI + WebSocket backend & bilingual HTML5 Canvas UI
│   └── cli.py                  # Unified CLI (validate, generate, simulate, score, benchmark, gui)
└── tests/                      # 75 automated pytest tests
```

---

## Disclaimer & License

> **Disclaimer**: This repository is a simulation and algorithmic engineering prototype. It is not a certified elevator safety controller (e.g., EN 81 / ASME A17.1) and must not be deployed on physical passenger-carrying hardware without formal safety certification.

Released under the [MIT License](LICENSE).
