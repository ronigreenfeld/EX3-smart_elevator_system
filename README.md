# Smart Elevator Destination Dispatch System

End-to-end real-time **Destination Dispatch System (DDS)** for multi-story buildings. Passengers enter their target floor prior to boarding, enabling online car allocation that minimizes total time-to-destination while reducing unnecessary stops.

The system includes a physics-accurate discrete-time simulator, schema-validated JSON/CSV contracts, a seeded traffic generator, a stateless marginal-cost allocator (`MCT-DDS`) benchmarked against `FCFS`, `SCAN`, and `ETD`, a real-time Web GUI, and an optional **ESP32** microcontroller deployment over Wi-Fi TCP.

## Documentation

| Document | Scope |
|----------|-------|
| [docs/SRS.md](docs/SRS.md) | Statement of Work, optimization problem formulation, kinematics, functional/non-functional requirements, `MCT-DDS` algorithm spec, and data contracts |
| [docs/DESIGN.md](docs/DESIGN.md) | Software Design Document — **Part A: High-Level Design (HLD)** (architecture, simulator–ESP32 decoupling, protocols) & **Part B: Low-Level Design (LLD)** (UML, state machine, classes, public APIs) |
| [docs/TESTING.md](docs/TESTING.md) | Verification strategy — JSON Schema contracts, unit tests, simulation invariants, stress/edge cases, benchmarks & ablation, and ESP32 HIL parity |
| [schemas/shared_class_contract.schema.json](schemas/shared_class_contract.schema.json) | Authoritative JSON Schema (Draft 2020-12) for configuration, requests, elevator states, responses, and simulation output |
| `docs/RESULTS.md` | Quantitative benchmark results, ablation findings, and conclusions *(generated after benchmarking)* |

## Architecture at a Glance

- **Core Stack**: Python 3.11+ (`pytest`, `jsonschema`), FastAPI + WebSocket + HTML5 Canvas Web GUI.
- **Hardware Target (Optional)**: ESP32 (C++ / Arduino-ESP32) over Wi-Fi TCP (NDJSON), running the identical stateless `MCT-DDS` algorithm with static memory allocation.
- **Key Invariant**: The simulator is the single source of physical truth; allocators are strictly **stateless** (`Request + ElevatorState[] -> Response`), eliminating state drift under stochastic boarding times.
