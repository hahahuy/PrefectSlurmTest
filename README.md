# PrefectSlurmTest

A working prototype of a **quantum job broker** — a platform that receives a user's quantum circuit handler, schedules it on HPC infrastructure, runs it on a quantum simulator, and returns structured results through a live monitoring dashboard.

Built with **Prefect** (orchestration) + **Slurm** (compute scheduling) + **Qiskit Aer** (quantum simulation). Designed so that swapping the local mock for a real HPC cluster or cloud QPU requires changing a single URL.

---

## This Branch vs Plan A

This branch (`multilang/planA`, formerly `rust/planA-2`) extends the original Plan A proposal with a **multi-language ingestion pipeline**. Plan A only accepted Python `.py` handlers; this branch accepts any of:

| Input | Language | Conversion |
|---|---|---|
| `.py` (Qiskit) | Python | `qasm3.dumps()` in-process |
| `.cpp` (CUDA-Q) | C++ / nvq++ | compile → run → stdout capture |
| `.cpp` (plain) | C++ / g++ | compile → run → stdout capture |
| `.rs` (roqoqo) | Rust / cargo | build → run → QASM2 → upgrade |
| `.qasm` (QASM 2) | OpenQASM 2 | Qiskit round-trip upgrade |
| `.qasm` (QASM 3) | OpenQASM 3 | direct — 0 hops |

**Key structural changes from Plan A:**

| Area | Plan A | This branch |
|---|---|---|
| Prefect tasks | `setup → submit → poll → collect` | `setup → ingest → submit → poll → collect` |
| `JobSubmit` fields | `handler_path` only | `handler_path` OR `ir_payload` (QASM3 string) |
| Executor prepare | `_load_handler` + `circuit_preparation_fn` | `ir_payload` path: `qasm3.loads()` directly |
| New subsystem | — | `src/ingestion/` — ConversionGraph + BFS + subprocess runner |
| Error taxonomy | Planned, not built | 6 typed ingestion errors (`CompileError`, `IngestionTimeoutError`, …) |
| Tests added | 0 | ~14 files (unit + integration) |

Backward compatible — all existing `.py` handlers work unchanged. Full comparison: [`docs/comparison-PA-vs-PA2.md`](docs/comparison-PA-vs-PA2.md)

---

## Docker (Recommended)

The fastest way to run the demo — no Python or package installation needed.

**Prerequisites:** [Docker](https://docs.docker.com/engine/install/) installed and running.

**Build the image** (once, ~5–10 min — pulls CUDA-Q base + installs Qiskit):

```bash
docker build -t quapp-hpc .
```

**Run (localhost only):**

```bash
docker run --rm -p 127.0.0.1:8001:8001 -p 127.0.0.1:4200:4200 -p 127.0.0.1:8002:8002 quapp-hpc
```

**Run (share with teammates on the same Wi-Fi):**

```bash
docker run --rm -p 8001:8001 -p 4200:4200 -p 8002:8002 quapp-hpc
```

| Service | URL |
|---|---|
| Dashboard | http://localhost:8002 |
| Prefect UI | http://localhost:4200 |
| Mock Slurm API | http://localhost:8001 |

Press `Ctrl+C` to stop.

**Using your own handler:** In the dashboard, use the "or upload .py:" button in the Submit Job panel to upload a handler file from your computer. The path field is filled automatically.

> Note: uploaded handlers are ephemeral — they are lost when the container stops.

---

## Quick Start (Python)

```bash
pip install -r requirements.txt
python run_demo.py
```

| Service | URL |
|---|---|
| Dashboard | http://localhost:8002 |
| Prefect UI | http://localhost:4200 |
| Mock Slurm API | http://localhost:8001 |

Press `Ctrl+C` to stop everything.

**Submit a test job from the dashboard:**
- Handler path: `handlers/handler.py`
- Payload: `{"qubit_number": 2, "qubit_name": "q", "classical_bit_number": 2, "classical_bit_name": "c"}`
- Device: `aer_simulator` · Shots: `1024`

Expected output: Bell state — roughly 50% `s_00`, 50% `s_11`.

**Python handlers in `handlers/`:**

| Handler | What it runs |
|---|---|
| `handler.py` | Reference Bell circuit |
| `handler_suppress.py` | Surface code d=3 vs d=5 logical error rate |
| `handler_qec.py` | Steane [[7,1,3]] logical error rate under depolarising noise |
| `handler_mirror.py` | Mirror randomized benchmarking |
| `handler_rb.py` | Standard randomized benchmarking |
| `handler_qv.py` | Quantum Volume measurement |
| `handler_qaoa.py` | QAOA MaxCut — full variational loop |
| `handler_vqe.py` | VQE H₂ ground state energy |
| `handler_tomo_state.py` | State tomography |
| `handler_tomo_process.py` | Process tomography |
| `qiskit_bell.py` | Bell circuit (Qiskit SDK style) |
| `qiskit_ghz.py` | GHZ state |
| `qiskit_grover.py` | Grover's algorithm |
| `qiskit_qft.py` | Quantum Fourier Transform |

**C++ handlers (compiled with `g++` or `nvq++`):**

| Handler | What it runs |
|---|---|
| `cpp_bell.cpp` | Bell state — plain g++ |
| `cpp_deutsch.cpp` | Deutsch-Jozsa algorithm — plain g++ |
| `cpp_qpe.cpp` | Quantum Phase Estimation — plain g++ |
| `cudaq_bell.cpp` | Bell state — CUDA-Q SDK |
| `cudaq_ghz.cpp` | GHZ state — CUDA-Q SDK |
| `cudaq_bv.cpp` | Bernstein-Vazirani — CUDA-Q SDK |
| `cudaq_grover.cpp` | Grover's algorithm — CUDA-Q SDK |

**QASM handlers:**

| Handler | What it runs |
|---|---|
| `qasm3_teleportation.qasm` | Quantum teleportation — OpenQASM 3 |
| `qasm3_phase_kickback.qasm` | Phase kickback — OpenQASM 3 |
| `qasm2_bernstein_vazirani.qasm` | Bernstein-Vazirani — OpenQASM 2 |
| `qasm2_swap_test.qasm` | SWAP test — OpenQASM 2 |

Each handler file contains its own payload schema in the module docstring.

---

## Architecture

Four services, HTTP-only boundaries:

```
:4200  Prefect Server + Worker    orchestrates the flow, tracks state, retries
:8001  Mock Slurm                 schedules and executes quantum jobs
:8002  Dashboard                  job submission, live queue, SSE log stream
       quapp_utils.py             shared handler utilities
```

Each service can be replaced independently. The Prefect flow knows nothing about quantum computing. Mock Slurm knows nothing about Prefect. The dashboard imports neither.

---

## Repository Layout

```
PrefectSlurmTest/
├── run_demo.py            Start all services
├── quapp_utils.py         Handler utility: counts_safe()
├── requirements.txt
│
├── handlers/              All handler files (Python, C++, QASM, Rust)
│
├── src/
│   ├── prefect_flow/      @flow + @task definitions, SlurmClient HTTP wrapper
│   ├── mock_slurm/        FastAPI REST API, job scheduler, Aer executor
│   ├── dashboard/         FastAPI UI, htmx partials, SSE log streaming
│   └── ingestion/         Multi-language ingestion pipeline (detect → convert → QASM3)
│
├── tests/                 unittest suite
├── jobs/                  Runtime artifact store — one dir per job
└── docs/                  Documentation (see docs/README.md)
```

---

## Writing a Handler

Create a Python file with two functions:

```python
from qiskit import QuantumCircuit
from quapp_utils import counts_safe

def processing(invocation_input: dict) -> QuantumCircuit:
    qc = QuantumCircuit(invocation_input["n_qubits"])
    # ... build circuit ...
    return qc

def post_processing(job_result) -> dict:
    counts = job_result.get_counts()
    total  = sum(counts.values())
    return {
        "counts":        counts_safe(counts),
        "probabilities": {"s_" + k: round(v / total, 6) for k, v in counts.items()},
        "total_shots":   total,
    }
```

> **`counts_safe()` is required.** Returning raw bitstring keys (`"00"`, `"11"`) causes the result UI to render an empty array. The utility prefixes them with `s_` to fix this. See `docs/quapp-official-pipeline.md` for the full explanation.

Submit via the dashboard: enter the handler file path and a JSON payload.
No server restart needed — the handler is freshly imported for every job.

---

## Configuration

| Env var | Default | Effect |
|---|---|---|
| `SLURM_URL` | `http://localhost:8001` | Point at a real Slurm cluster to migrate |
| `JOB_TTL_DAYS` | `7` | Days before job artifact dirs are auto-deleted |
| `POLL_INTERVAL_SECONDS` | `2.0` | Base polling interval (doubles each attempt, cap 60s) |
| `MAX_POLL_SECONDS` | `300.0` | Timeout before `poll_status` raises `TimeoutError` |
| `PREFECT_API_URL` | `http://localhost:4200/api` | Prefect server the dashboard talks to |

---

## Tests

```bash
python -m unittest discover -s tests -p "test_*.py"
```

---

## Documentation

| Doc | What it answers |
|---|---|
| [`docs/overview.md`](docs/overview.md) | Architecture, design decisions, full job lifecycle, migration path |
| [`docs/quapp-official-pipeline.md`](docs/quapp-official-pipeline.md) | Handler contract — confirmed API surface, quirks, error behaviour |
| [`docs/comparison-PA-vs-PA2.md`](docs/comparison-PA-vs-PA2.md) | Plan A vs Plan A-2 ingestion architecture tradeoffs |
| [`docs/README.md`](docs/README.md) | Doc map — which document to read for what |

---

## Migrating to a Real Cluster

The system is structured so each concern is isolated:

| Change | Where | Scope |
|---|---|---|
| Point at real Slurm REST API | `SLURM_URL` env var | 1 line |
| Switch to `sbatch`/`squeue` CLI | `src/prefect_flow/slurm_client.py` | 1 file |
| Move artifacts to shared NFS | `JOBS_DIR` in `src/mock_slurm/executor.py` | 1 constant |
| Add QPU provider (IBM, Braket, IonQ) | New provider plugin in `src/ingestion/` | New file |

Flow logic, dashboard, and handler code transfer unchanged.
