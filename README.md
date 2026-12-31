# Smart Elevator Destination Dispatch System

End-to-end real-time **Destination Dispatch System (DDS)** for multi-story buildings. Passengers specify their target floor prior to boarding, enabling online stateless car allocation (`MCT-DDS`) that minimizes total time-to-destination while cutting intermediate stops in half.

---

## Highlights

- **Stateless Marginal-Cost Allocator (`MCT-DDS`)**: Reduces average Time-to-Destination by **40.2% vs. SCAN** and **21.9% vs. selfish ETD** under Up-Peak traffic, while cutting intermediate stops per passenger by **40%–57%** across all tested regimes (5-seed benchmarks).
- **Analytical Discrete-Event Simulator (DES)**: Exact triangular/trapezoidal kinematics, braking commit-point (`Next Committable Floor`), stochastic `boarding_time_s` sampling, hard person & weight capacity enforcement, and local/express floor zoning.
- **Strict JSON Schema Compliance**: 100% aligned with Draft 2020-12 contract ([schemas/shared_class_contract.schema.json](schemas/shared_class_contract.schema.json)) across `SimulationConfig`, `RequestsCsvRow`, `ElevatorState`, `Response`, and `OutputCsvRow`.
- **Interactive Bilingual Web GUI (EN / עברית)**: Pure-observer FastAPI + WebSocket + HTML5 Canvas visualizer featuring a **3-way algorithm race**, live progress bars, destination-badged waiting queues, live incremental KPIs, hover tooltips, quick presets, and a dynamic **Custom Building Builder + JSON Export**.
- **Comprehensive Test Suite**: 71 automated `pytest` tests covering JSON Schema contracts, unit physics, simulation invariants, saturation stress, multi-seed benchmarks, and Web GUI API/WebSocket streaming.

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

### 3. Launch the Interactive Web GUI
```bash
python -m src.cli gui
```
Open **http://127.0.0.1:8000** in your browser (supports English & Hebrew toggle, 3-way race presets, keyboard shortcuts `Space` / `←` `→` / `R`, and Custom Building JSON export).

### 4. CLI Workflows
```bash
# Generate deterministic requests.csv from a SimulationConfig JSON
python -m src.cli generate --config configs/office_20f_4e.json --output outputs/requests.csv --profile up_peak --duration 600

# Run a simulation and export OutputCsvRow CSV
python -m src.cli simulate --config configs/office_20f_4e.json --requests outputs/requests.csv --output outputs/output.csv --algorithm mct_dds

# Run the 5-seed multi-scenario benchmark & ablation suite
python -m src.cli benchmark --duration 900 --seeds 42,101,202,303,404
```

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
├── configs/                    # Sample schema-valid SimulationConfig JSONs
│   ├── office_20f_4e.json
│   ├── express_tower_20f_4e.json
│   └── residential_basement_10f_2e.json
├── src/
│   ├── models/                 # Schema-aligned immutable domain models
│   ├── io/                     # Draft 2020-12 ContractValidator, JSON/CSV I/O
│   ├── generator/              # Seeded Poisson RequestGenerator
│   ├── simulator/              # Kinematics, IQueuePolicy, ElevatorCar, DES SimulationEngine
│   ├── allocators/             # IAllocator, FCFS, SCAN, ETD, MCT-DDS
│   ├── analytics/              # MetricsCalculator, Multi-Seed BenchmarkRunner
│   ├── gui/                    # FastAPI + WebSocket backend & bilingual HTML5 Canvas UI
│   └── cli.py                  # Unified CLI (generate, simulate, benchmark, gui)
└── tests/                      # 71 automated pytest tests
```
