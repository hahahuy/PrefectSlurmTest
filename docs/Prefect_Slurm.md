# How PrefectSlurmTest Works — Architecture & Onboarding

**Audience:** Python developers joining the project. Quantum/Slurm/Prefect background not assumed.
**State:** Current codebase, including all quick-win improvements applied 2026-03-28.

---

## What This System Is

PrefectSlurmTest is a **quantum job broker**. It sits between a user who wants to run a quantum circuit and the compute infrastructure that actually runs it. Today that infrastructure is a local simulator; tomorrow it can be a real HPC cluster or a cloud QPU.

The system answers three questions a quantum job raises:

| Question | Answered by |
|---|---|
| What should run, in what order, with retries on failure? | **Prefect** (orchestration) |
| Where should it run, and how is it scheduled? | **Slurm / Mock Slurm** (compute) |
| How does the user submit, monitor, and retrieve results? | **Dashboard** (UI) |

These three concerns are implemented as three completely separate services that communicate only over HTTP. None of them import from each other.

---

## The Four Components

```
┌───────────────────────────────────────────────────────────┐
│                     Your machine                          │
│                                                           │
│  :4200  Prefect Server          Prefect Worker            │
│         (state + UI)            (runs the flow)           │
│                    ↕ Prefect API                          │
│  :8002  Dashboard               ← user submits here       │
│                    ↕ HTTP                                 │
│  :8001  Mock Slurm              ← runs the quantum job    │
│                                                           │
└───────────────────────────────────────────────────────────┘
```

### Prefect Server + Worker (`:4200`)

Prefect is the **workflow orchestrator**. It knows nothing about quantum computing or Slurm internals — it only knows about steps, their order, and what to do when they fail.

The workflow (`quantum_hpc_job` flow) has four sequential steps:

```
setup_job  →  submit_job  →  poll_status  →  collect_result
              (retry ×3)     (retry ×5)
```

Each step is a `@task`. Prefect tracks the state of each task (Pending → Running → Completed / Failed / Retrying), stores logs, and shows all of it in the live UI at `:4200`.

**Why Prefect and not a plain script?** Retries, state tracking, and the live dashboard come for free. When `submit_job` fails because Mock Slurm is momentarily overloaded, Prefect retries it automatically — with no code beyond a decorator argument. The dashboard shows the retry arc animating in real time.

### Mock Slurm (`:8001`)

Mock Slurm is a **FastAPI server that pretends to be a Slurm cluster**. It uses real Slurm vocabulary: integer job IDs, state strings `PENDING / RUNNING / COMPLETED / FAILED / CANCELLED / TIMEOUT`, REST endpoints shaped like the real `slurmrestd` API.

When a job is submitted to Mock Slurm, it runs three sequential steps inside a thread pool:

```
prepare   →  execute  →  finalize
```

| Step | What it does |
|---|---|
| **prepare** | Imports the user's handler module. Calls `processing(payload)` → gets a `QuantumCircuit`. Saves `circuit.json` (QPY format) and `circuit.qasm` (OpenQASM 3, human-readable). |
| **execute** | Sends the circuit to a `ProcessPoolExecutor` where `AerSimulator` runs it in an isolated OS process. Saves `result.json`. |
| **finalize** | Calls `post_processing(result)` on the same handler module. Saves `output.json` — the user-facing result. |

Everything is written to `jobs/{job_id}/` on disk. Each file is written atomically (temp file → rename) so the dashboard never reads a half-written file.

**Why a separate process for Aer?** Qiskit's `AerSimulator` has an internal C++ thread pool that is not safe for concurrent calls from multiple Python threads. Running each circuit in its own OS process gives it its own isolated Aer runtime, so multiple jobs execute truly in parallel with no serialisation.

### Dashboard (`:8002`)

The dashboard is a **FastAPI + htmx + Jinja2 web UI** with no JavaScript framework. It has three jobs:

1. **Job submission** — HTML form that triggers a Prefect flow run via the Prefect API.
2. **Queue view** — live table of all jobs, refreshed every 3 seconds via htmx partial requests.
3. **Job detail** — per-job page showing: an animated SVG pipeline diagram, step cards (prepare / execute / finalize), a live log stream via Server-Sent Events, and a histogram of the quantum result.

### `run_demo.py` — The Launcher

One script that starts all four processes (Prefect server, Prefect worker, Mock Slurm, Dashboard), runs health checks on each, and shuts them all down cleanly on `Ctrl+C`. Contains zero business logic.

---

## The Job Lifecycle — End to End

```
1. User fills form on Dashboard (:8002)
        ↓
2. Dashboard calls Prefect API → triggers quantum_hpc_job flow
        ↓
3. Prefect Worker runs setup_job → validates handler path + payload
        ↓
4. submit_job → POST :8001/jobs → Mock Slurm returns job_id (e.g. 1003)
        ↓
5. poll_status → GET :8001/jobs/1003 every 2s (exponential backoff, capped 60s)
   Meanwhile, Mock Slurm thread pool is running:
     prepare  → processing()  → circuit.json + circuit.qasm
     execute  → ProcessPool   → AerSimulator → result.json
     finalize → post_processing() → output.json
        ↓
6. State reaches COMPLETED
        ↓
7. collect_result → GET :8001/jobs/1003/output → returns output.json content
        ↓
8. Flow completes. Dashboard fetches result, renders histogram.
```

---

## The Handler Contract — What Users Write

A Quapp handler is a Python file with exactly two functions:

```python
def processing(invocation_input: dict) -> QuantumCircuit:
    # Build and return a circuit. Never execute it here.
    ...

def post_processing(job_result: qiskit.result.Result) -> dict:
    # Transform the backend result into any JSON-serialisable dict.
    ...
```

The platform calls `processing()` → executes the circuit → calls `post_processing()`. The return value of `post_processing()` is what the user sees.

**Critical rule:** Numeric-string keys in the returned dict (`"00"`, `"11"`) cause Quapp's JSON serialiser to render the value as `[]`. Always prefix measurement keys using the provided utility:

```python
from quapp_utils import counts_safe
counts_safe({"00": 512, "11": 512})
# → {"s_00": 512, "s_11": 512}
```

`quapp_utils.py` lives at the project root. The handler loader (`_load_handler`) ensures the project root is on `sys.path` before importing any handler, so `from quapp_utils import counts_safe` always works regardless of where the handler file lives.

**Hot reload:** The handler is freshly imported for every job via `importlib.util.spec_from_file_location`. Editing `handler.py` and resubmitting immediately runs the new code — no server restart.

---

## Key Design Decisions and Why

### 1. HTTP-only boundaries between components

`mock_slurm/`, `prefect_flow/`, and `dashboard/` share zero Python imports. They communicate exclusively over HTTP on `localhost`. This is not incidental — it is the portability guarantee:

- Swap Mock Slurm for a real Slurm cluster → change one URL in `slurm_client.py`. Nothing else changes.
- Swap the dashboard for a different frontend → the other two services are untouched.
- Swap Prefect for a different orchestrator → Mock Slurm and the dashboard are untouched.

### 2. Slurm-authentic API shape

Mock Slurm uses real Slurm vocabulary throughout: integer job IDs, canonical state names, REST endpoint shapes that mirror `slurmrestd`. The Prefect flow is written against this shape — not against any mock-specific contract. The migration path to a real cluster is a URL change, not a rewrite.

### 3. Disk-persisted artifacts

Every job writes four files to `jobs/{job_id}/`:

| File | Contents |
|---|---|
| `circuit.json` | QPY-serialised circuit (base64) + metadata |
| `circuit.qasm` | OpenQASM 3 text — human-readable, provider-agnostic |
| `result.json` | Full raw Aer result dict |
| `output.json` | User-facing result from `post_processing()` |
| `steps.log` | Append-only execution log, tailed by SSE stream |

Artifacts survive crashes. The log file is the live source for the dashboard's SSE stream. `circuit.qasm` is the forward-compatibility artefact — when a real QPU provider is added, it reads this file directly rather than requiring any format conversion.

### 4. Exponential backoff in polling

`poll_status` sleeps `min(poll_interval × 2ⁿ, 60s)` between polls, where `n` is the attempt count. Starts at 2 seconds, doubles each miss, caps at 60 seconds. This matters because:

- Local Aer jobs finish in seconds — early polls are fine.
- Real QPU jobs queue for hours — tight polling would burn connections and Prefect worker threads for no reason.

The cap at 60 seconds keeps the flow responsive without hammering a slow cluster.

### 5. ProcessPoolExecutor for Aer isolation

The `execute` step submits the circuit to a module-level `ProcessPoolExecutor` rather than running `AerSimulator` directly in the thread. Each worker process has its own isolated Aer C++ runtime. Multiple concurrent jobs execute their circuits truly in parallel — no global serialisation lock. The thread pool in `Scheduler` (`ThreadPoolExecutor`) handles the prepare/finalize bookkeeping and waits on the future from the process pool.

### 6. Cancellation wired end to end

Each job has a `threading.Event` cancel flag. Between each step in `execute_job`, the flag is checked. If it is set, the job transitions to `CANCELLED` and stops cleanly — it never interrupts mid-step. The dashboard's Cancel button calls `DELETE /jobs/{id}` on Mock Slurm, which sets the flag. Prefect detects `CANCELLED` from `poll_status` and closes the flow run cleanly.

### 7. Job TTL cleanup

A background daemon thread wakes every hour and deletes `jobs/{id}/` directories whose mtime is older than `JOB_TTL_DAYS` (default: 7, configurable via env var). Prevents unbounded disk growth in long-running demo or CI environments.

---

## File Map

```
PrefectSlurmTest/
│
├── run_demo.py                   Launcher — starts all 4 services
├── quapp_utils.py                Shared handler utilities (counts_safe)
├── requirements.txt
│
├── src/
│   ├── prefect_flow/
│   │   ├── flow.py               @flow quantum_hpc_job — step ordering
│   │   ├── tasks.py              @task setup/submit/poll/collect
│   │   └── slurm_client.py       HTTP client for Mock Slurm API
│   │
│   ├── mock_slurm/
│   │   ├── server.py             FastAPI REST API (:8001)
│   │   ├── scheduler.py          Job queue + TTL cleanup daemon
│   │   ├── executor.py           prepare/execute/finalize logic
│   │   └── models.py             JobRecord, JobState, StepInfo
│   │
│   ├── dashboard/
│   │   ├── server.py             FastAPI UI + htmx partials (:8002)
│   │   ├── sse.py                SSE log streaming (tails steps.log)
│   │   └── templates/            Jinja2 HTML templates
│   │
│   └── test/
│       └── handler.py            Reference Quapp handler (Bell circuit)
│
├── tests/                        unittest suite (one file per module)
│
├── jobs/                         Auto-created at runtime
│   └── {job_id}/
│       ├── circuit.json
│       ├── circuit.qasm
│       ├── result.json
│       ├── output.json
│       └── steps.log
│
└── docs/
    ├── README.md                 Doc map (start here)
    ├── Prefect_Slurm.md          This file
    ├── quapp-pipeline.md         Handler contract, confirmed attributes, quirks
    ├── report.md                 Plain-language explainer for stakeholders
    └── suggestions.md            Roadmap for production-grade v2
```

---

## Environment Variables

| Variable | Default | Effect |
|---|---|---|
| `SLURM_URL` | `http://localhost:8001` | Where the Prefect flow sends jobs. Point at a real cluster here. |
| `JOB_TTL_DAYS` | `7` | Days before job artifact directories are deleted by the cleanup daemon. |
| `POLL_INTERVAL_SECONDS` | `2.0` | Base poll interval for `poll_status`. Doubles each attempt, cap 60s. |
| `MAX_POLL_SECONDS` | `300.0` | Total timeout for `poll_status` before raising `TimeoutError`. |
| `PREFECT_API_URL` | `http://localhost:4200/api` | Where the dashboard talks to Prefect to trigger flow runs. |

---

## Running the System

```bash
pip install -r requirements.txt
python run_demo.py
```

```
Dashboard  →  http://localhost:8002
Prefect UI →  http://localhost:4200
Mock Slurm →  http://localhost:8001
```

Press `Ctrl+C` to stop all services.

---

## Running the Tests

```bash
python -m unittest discover -s tests -p "test_*.py"
```

Tests are grouped by module:

| File | Tests for |
|---|---|
| `test_executor.py` | prepare / execute / finalize steps, error paths |
| `test_models.py` | JobRecord, JobState, StepInfo data model |
| `test_scheduler.py` | Job submission, cancellation, concurrent jobs |
| `test_slurm_server.py` | Mock Slurm REST endpoints |
| `test_tasks.py` | Prefect tasks (mocked SlurmClient) |
| `test_dashboard.py` | Dashboard form handling |

---

## What This System Does Not Yet Do

These are known gaps, documented with full detail and a prioritised roadmap in `docs/suggestions.md`:

- **Single quantum provider only** — locked to Qiskit Aer locally. No IBM Quantum, AWS Braket, Azure Quantum, or IonQ integration yet.
- **No job router** — `device` is a freeform string passed through unchanged. No cost, queue-depth, or fidelity-based routing.
- **Disk-only job store** — no database. No query, no cross-node sharing, no long-term history.
- **No authentication** — all users see all jobs.
- **No cost tracking** — no visibility into QPU spend.
- **Polling only** — no webhook/callback support for long-running QPU queue waits.

---

## Migration Path to a Real Cluster

The architecture is deliberately structured so the migration path is narrow:

| What to change | Where | Effort |
|---|---|---|
| Point at real Slurm REST API | `SLURM_URL` env var | 1 line |
| Switch to `sbatch`/`squeue` CLI | `slurm_client.py` — rewrite HTTP calls to `subprocess` | 1 file |
| Move artifact paths to shared NFS | `JOBS_DIR` in `executor.py` | 1 constant |
| Add auth headers for real Slurm | `slurm_client.py` | ~10 lines |

`prefect_flow/flow.py`, `prefect_flow/tasks.py`, `dashboard/`, and all handler code transfer unchanged.
