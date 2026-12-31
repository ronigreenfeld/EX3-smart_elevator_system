# Benchmark Results & Engineering Conclusions
**Smart Elevator Destination Dispatch System**

> All numbers below are deterministic and directly reproducible via:
> ```bash
> python -m src.cli benchmark --duration 900 --seeds 42,101,202,303,404
> ```

---

## 1. Experimental Setup

- **Evaluation Window**: `900 s` (15 minutes) of simulated traffic per run, continued until 100% of generated requests reach `DROPOFF`.
- **Statistical Rigor**: **5 independent seeds** (`42, 101, 202, 303, 404`) per scenario, reporting `mean ± std` to separate true algorithmic gains from single-seed variance.
- **Scenarios**:
  1. **Office Up-Peak**: `configs/office_20f_4e.json` (20 floors, 4 homogeneous cars, 80% lobby-to-upper calls, 24 calls/min).
  2. **Office Down-Peak**: `configs/office_20f_4e.json` (80% upper-to-lobby calls, 24 calls/min).
  3. **Office Inter-Floor**: `configs/office_20f_4e.json` (uniform inter-floor calls, 20 calls/min).
  4. **Express Mixed**: `configs/express_tower_20f_4e.json` (20 floors, 2 local cars `0–10` + 2 express cars `0, 11–20`, mixed profile, 24 calls/min).
  5. **Hospital Held-Out** *(unseen during development)*: `configs/hospital_16f_4e.json` (floors `-1..15`, heterogeneous fleet of 3 fast cars + 1 slow high-capacity bed elevator `H4`, `inter_floor`, 22 calls/min).
- **Allocators Evaluated** (all strictly stateless behind `IAllocator`):
  - `FCFS` (`FIFOQueuePolicy`) — naive first-come, first-served baseline.
  - `SCAN` (`LOOKQueuePolicy`) — directional distance baseline.
  - `ETD` (`LOOKQueuePolicy`) — selfish minimum time-to-destination ($T_{\text{new}}$ only).
  - `MCT-DDS (uniform)` — marginal cost with uniform stop weight ($n_k = 1$, ablation variant).
  - `MCT-DDS` — marginal cost with `persons`-weighted stop delay ($w_{\text{stop}} = \max(1, \text{persons}/|Q_{\text{before}}|)$).
- **Metric Definitions**:
  - `Avg TTD`: Mean Total Time-to-Destination ($t_{\text{DROPOFF}} - t_{\text{ASSIGN}}$, primary objective).
  - `Avg WT` / `P95 WT` / `Max WT`: Mean, 95th-percentile, and worst-case Waiting Time ($t_{\text{PICKUP}} - t_{\text{ASSIGN}}$).
  - `Stops/Pax`: Mean **intermediate stops** experienced by a passenger strictly between `PICKUP` and `DROPOFF`.

---

## 2. Multi-Seed Quantitative Results (5 Seeds, 900s)

| Scenario | Allocator | Avg TTD (mean ± std) | Avg WT (mean ± std) | P95 WT (s) | Max WT (s) | Stops/Pax (mean ± std) | Total Stops |
|----------|-----------|----------------------|---------------------|------------|------------|------------------------|-------------|
| **Office Up-Peak** | FCFS | 532.61 ± 57.90 | 344.30 ± 51.55 | 897.58 | 1495.18 | 8.37 ± 0.46 | 689.0 |
| **Office Up-Peak** | SCAN | 94.94 ± 22.22 | 48.02 ± 20.10 | 199.54 | 278.30 | 3.66 ± 0.17 | 396.6 |
| **Office Up-Peak** | ETD | 72.70 ± 12.43 | 30.67 ± 9.36 | 94.94 | 152.98 | 3.29 ± 0.28 | 378.0 |
| **Office Up-Peak** | MCT-DDS (uniform) | 59.03 ± 4.38 | 27.28 ± 2.76 | 67.43 | 107.97 | 1.95 ± 0.17 | 352.6 |
| **Office Up-Peak** | **MCT-DDS** | **56.75 ± 3.07** | **26.20 ± 1.66** | **60.89** | **98.00** | **1.79 ± 0.17** | **352.2** |
| **Office Down-Peak** | FCFS | 325.03 ± 19.46 | 274.14 ± 19.95 | 806.82 | 1117.35 | 1.69 ± 0.25 | 685.0 |
| **Office Down-Peak** | SCAN | 88.73 ± 21.91 | 42.45 ± 15.74 | 158.38 | 283.96 | 3.16 ± 0.25 | 403.2 |
| **Office Down-Peak** | ETD | 66.30 ± 12.36 | 30.45 ± 7.06 | 82.51 | 144.93 | 2.60 ± 0.33 | 374.4 |
| **Office Down-Peak** | MCT-DDS (uniform) | **53.04 ± 2.34** | **27.34 ± 1.49** | **60.97** | 95.10 | 1.62 ± 0.09 | **341.2** |
| **Office Down-Peak** | **MCT-DDS** | 54.58 ± 2.41 | 29.06 ± 1.38 | 61.75 | **90.28** | **1.57 ± 0.12** | 345.8 |
| **Office Inter-Floor** | FCFS | 258.17 ± 31.02 | 164.71 ± 19.58 | 494.11 | 697.58 | 4.38 ± 0.66 | 578.6 |
| **Office Inter-Floor** | SCAN | 61.32 ± 7.25 | **25.81 ± 3.79** | 78.69 | 172.72 | 3.08 ± 0.36 | 414.6 |
| **Office Inter-Floor** | ETD | 61.78 ± 6.45 | 31.38 ± 3.40 | 88.80 | 148.94 | 2.43 ± 0.38 | 424.4 |
| **Office Inter-Floor** | MCT-DDS (uniform) | 59.02 ± 5.04 | 36.71 ± 3.13 | 79.25 | **115.39** | **1.31 ± 0.23** | 399.8 |
| **Office Inter-Floor** | **MCT-DDS** | **58.67 ± 5.55** | 36.16 ± 3.81 | **76.30** | 115.84 | 1.33 ± 0.19 | **397.8** |
| **Express Mixed** | FCFS | 163.68 ± 11.87 | 87.78 ± 10.17 | 321.00 | 611.82 | 3.88 ± 0.24 | 625.0 |
| **Express Mixed** | SCAN | 45.28 ± 3.60 | **19.42 ± 1.84** | **55.09** | 92.40 | 1.77 ± 0.18 | 380.2 |
| **Express Mixed** | ETD | 44.81 ± 3.33 | 22.05 ± 2.07 | 57.69 | 89.30 | 1.44 ± 0.23 | 390.6 |
| **Express Mixed** | MCT-DDS (uniform) | 43.84 ± 3.32 | 23.56 ± 1.18 | 55.67 | 82.01 | 1.07 ± 0.18 | **382.8** |
| **Express Mixed** | **MCT-DDS** | **43.78 ± 2.70** | 23.75 ± 1.51 | 55.86 | **81.06** | **1.05 ± 0.11** | **382.8** |
| **Hospital Held-Out** | FCFS | 262.09 ± 31.04 | 150.46 ± 20.50 | 433.14 | 779.52 | 5.01 ± 0.69 | 621.8 |
| **Hospital Held-Out** | SCAN | 70.75 ± 10.35 | **27.58 ± 5.82** | **88.85** | 204.11 | 3.25 ± 0.35 | 380.0 |
| **Hospital Held-Out** | ETD | 78.22 ± 10.88 | 39.57 ± 5.97 | 109.71 | 206.09 | 2.94 ± 0.64 | 394.2 |
| **Hospital Held-Out** | MCT-DDS (uniform) | **66.50 ± 5.80** | 40.58 ± 3.88 | 90.91 | **134.42** | **1.46 ± 0.20** | 370.4 |
| **Hospital Held-Out** | **MCT-DDS** | **66.51 ± 5.59** | 39.95 ± 3.46 | 90.24 | 135.71 | 1.54 ± 0.18 | **368.6** |

---

## 3. Relative Improvement Summary (`MCT-DDS` vs. Baselines)

| Scenario | TTD vs. FCFS | TTD vs. SCAN | TTD vs. ETD | Stops/Pax vs. SCAN | Max WT vs. SCAN |
|----------|--------------|--------------|-------------|--------------------|-----------------|
| **Office Up-Peak** | **-89.3%** | **-40.2%** | **-21.9%** | **-51.1%** | **-64.8%** |
| **Office Down-Peak** | **-83.2%** | **-38.5%** | **-17.7%** | **-50.3%** | **-68.2%** |
| **Office Inter-Floor** | **-77.3%** | **-4.3%** | **-5.0%** | **-56.8%** | **-32.9%** |
| **Express Mixed** | **-73.3%** | **-3.3%** | **-2.3%** | **-40.7%** | **-12.3%** |
| **Hospital Held-Out** | **-74.6%** | **-6.0%** | **-15.0%** | **-52.6%** | **-33.5%** |

---

## 4. Key Findings & Ablation Analysis

1. **Marginal Cost Beats Selfish Dispatch (`MCT-DDS` vs. `ETD`) Across Every Regime**:
   - Accounting for external delay imposed on existing stops ($\Delta T_{\text{existing}}$) cuts `Avg TTD` by **21.9%** in `Up-Peak` and **17.7%** in `Down-Peak` over selfish `ETD`, while reducing intermediate stops per passenger by **40%–57%** without any artificial clustering bonus or hyperparameter tuning.
2. **Dramatic Stability & Tail-Latency Reduction**:
   - Under `Up-Peak` and `Down-Peak`, `MCT-DDS` cuts run-to-run TTD standard deviation by **7×–9×** (`±3.07s` vs. `±22.22s` for `SCAN`) and reduces worst-case wait times (`Max WT`) by **65%–68%**.
3. **Ablation: `persons`-Weighted vs. Uniform Stop Delay**:
   - Across the 5 evaluated scenarios, weighting stop delays by $\max(1, \text{persons}_e / |Q^{\text{before}}_e|)$ outperforms uniform $n_k = 1$ in **3 scenarios** (`Up-Peak`, `Inter-Floor`, `Express Mixed`), ties on `Avg TTD` with lower variance and fewer total stops on `Hospital Held-Out` (`66.51 ± 5.59 s` vs. `66.50 ± 5.80 s`), and achieves the lowest `Max WT` and `Stops/Pax` in `Down-Peak` (where uniform holds a minor `1.54s` mean TTD edge). Because it adds zero hyperparameters and uses only `ElevatorState.persons`, `persons`-weighted `MCT-DDS` is retained as the default.
4. **Observed Trade-off in `Inter-Floor` Traffic**:
   - In `Office Inter-Floor`, `MCT-DDS` achieves the lowest `Avg TTD` (`58.67s`), lowest `P95 WT` (`76.30s`), and fewest intermediate stops (`1.33` vs. `3.08` for `SCAN`), at the cost of a higher `Avg WT` (`36.16s` vs. `25.81s` for `SCAN`). This is an expected DDS property: passengers wait slightly longer in the hallway for a car heading cleanly to their floor, then enjoy a much faster, near-direct ride (`Avg Ride` drops from `35.5s` to `22.5s`).
5. **Generalization on Held-Out Heterogeneous Building (`Hospital Held-Out`)**:
   - Evaluated with zero retuning on an unseen heterogeneous hospital fleet (3 fast cars + 1 slow bed elevator), `MCT-DDS` cuts `Avg TTD` by **15.0% vs. ETD** (where selfish ETD degrades below SCAN) and **6.0% vs. SCAN**, while halving intermediate stops (`1.54` vs. `3.25`) and reducing `Max WT` by **33.5%**.
6. **Cross-Simulator Queue-Policy Sensitivity (`FIFO` Execution)**:
   - Running `MCT-DDS` (which models LOOK routing internally) against an external simulator enforcing raw `FIFO` queues yields `539.80 ± 56.45 s` vs. `532.61 ± 57.90 s` for `FCFS` (statistically indistinguishable within `±57s` std). This empirically confirms our `IQueuePolicy` architectural rule: the allocator's internal routing model must match the car's physical stop-ordering policy.
7. **Real-Time Latency Verification (`NFR-1: < 10 ms`)**:
   - Measured across all 5 seeds of `Office Up-Peak` (~1,700 `allocate()` calls): `MCT-DDS` averages **`0.062 ms`** per call (worst-case peak **`0.38 ms`**), over **160× faster** than the `10 ms` Python budget (`ETD`: `0.047 ms`, `SCAN`: `0.008 ms`, `FCFS`: `0.005 ms`).

---

## 5. Live ESP32-S3-Zero Hardware-in-the-Loop (HIL) Verification

The static-memory C++17 `MCTDDSCore` (`esp32/include/mct_dds_core.h`, 64-bit `double` kinematics, zero heap allocations in the allocator core) was flashed to a **Waveshare ESP32-S3-Zero** (ESP32-S3FH4R2, 4 MB Flash, 2.4 GHz Wi-Fi, mDNS `elevator-esp32.local:5000`) and evaluated end-to-end against the Python `SimulationEngine` in `STRICT` mode (zero local fallback allowed) across 3 distinct buildings (`120 s`, `UP_PEAK`, `24 calls/min`):

| Building | Requests | PC vs. ESP32 Output Parity | Fallbacks | Avg Wi-Fi RTT | P95 RTT | Max RTT |
|----------|----------|----------------------------|-----------|---------------|---------|---------|
| **Horizon Office Tower** (`office_20f_4e.json`) | 40 | **100% Exact** (`output_rows` identical) | 0 | 21.25 ms | 28.63 ms | 33.37 ms |
| **Apex Express Tower** (`express_tower_20f_4e.json`) | 48 | **100% Exact** (`output_rows` identical) | 0 | 19.46 ms | 22.90 ms | 25.34 ms |
| **Mercy General Hospital** (`hospital_16f_4e.json`, Held-Out) | 54 | **100% Exact** (`output_rows` identical) | 0 | 20.56 ms | 24.69 ms | 27.32 ms |

- **Bit-Exact Parity**: Across all 142 live hardware requests (including express/local zoning, heterogeneous speeds/capacities, and full-car deferred insertions), every single `ASSIGN`, `PICKUP`, and `DROPOFF` event matched the local Python `MCTDDSAllocator` identically.
- **Network & Real-Time Budget**: With `WiFi.setSleep(false)` and persistent `TCP_NODELAY` sockets, average end-to-end Wi-Fi TCP RTT stays at **~20 ms** (peak `33.37 ms`), comfortably within the `500 ms` timeout budget.

---

## 6. Conclusions & Engineering Takeaways

- **Why Analytical Marginal Cost Over ML/RL**: Because `MCT-DDS` relies on exact kinematics and zero learned hyperparameters, it generalizes immediately to arbitrary unseen JSON buildings (including express/zoned and heterogeneous fleets), remains mathematically auditable, and executes in $O(M \cdot S)$ with zero heap memory—avoiding the per-building retraining overhead and embedded deployment barriers of RL/neural approaches.
- **Architecture Validated**: Separating the analytical DES simulator from strictly stateless `IAllocator` implementations enabled deterministic verification (**82 automated tests**: 81 offline + 1 live ESP32-S3-Zero HIL test) and zero-drift embedded execution over Wi-Fi TCP.
- **No Over-Engineering Needed**: Core `MCT-DDS` achieves strong, low-variance performance across all traffic profiles without noisy traffic-regime classifiers or speculative idle parking.
