# Prefect + Slurm: Concepts, Demo Design, and Real-World Feasibility

**Project:** PrefectSlurmTest
**Date:** 2026-03-27
**Audience:** Python developers new to HPC orchestration

---

## 1. What is Slurm?

### The core problem it solves

Imagine a university with 200 powerful computers shared by 500 researchers. Without a manager, everyone SSH's into machines and hogs resources — chaos.

**Slurm is the queue manager for that shared computer lab.**

You don't sit down at a machine yourself. You fill out a job request form (`sbatch`) describing what you need:

```bash
#!/bin/bash
#SBATCH --job-name=my_simulation
#SBATCH --cpus-per-task=8
#SBATCH --mem=32G
#SBATCH --time=02:00:00
#SBATCH --gres=gpu:1

python train.py --config config.yaml
```

Slurm reads it, puts you in a queue, and when the right machines are free, it runs your script there — without you babysitting it.

### What Slurm is NOT

- Not a workflow engine — it doesn't know what step 1, step 2, step 3 are
- Not a Python library — it's a system daemon running on Linux clusters
- Not autoscaling by default — once a job is allocated resources, those are locked in for the job's lifetime

### Key vocabulary

| Term | Plain meaning |
|------|---------------|
| **Node** | One physical or virtual computer in the cluster |
| **Partition** | A named group of nodes (e.g. `gpu`, `short`, `long`) |
| **Job** | One submitted unit of work (one `sbatch` call) |
| **Job ID** | Integer assigned by Slurm to track your job (e.g. `10427`) |
| **`sbatch`** | Submit a job script to the queue |
| **`squeue`** | See what jobs are queued or running |
| **`scancel`** | Kill a job |
| **`sacct`** | View history and accounting for past jobs |

### Job lifecycle

```
You call sbatch
    → PENDING   (waiting in queue for free nodes)
    → RUNNING   (nodes allocated, script executing)
    → COMPLETED (script exited cleanly)
      or FAILED (script crashed)
      or CANCELLED (you or admin called scancel)
      or TIMEOUT (hit the --time wall clock limit)
```

---

## 2. What is Prefect?

### The core problem it solves

You have a multi-step Python pipeline:

1. Fetch data from an API
2. Clean it (only after step 1)
3a. Process batch A } in parallel
3b. Process batch B }
4. Combine results (only after 3a and 3b)
5. Save to database

If you write this as a plain Python script, you get no visibility into which step failed, no automatic retries, no live dashboard, no way to rerun from step 3 after fixing a bug in step 3a.

**Prefect is the recipe manager for multi-step Python workflows.**

You decorate your functions:

```python
from prefect import flow, task

@task(retries=3, retry_delay_seconds=10)
def fetch_data(url: str) -> dict:
    return requests.get(url).json()

@task
def clean(data: dict) -> dict:
    return {k: v for k, v in data.items() if v is not None}

@flow(name="my-pipeline", log_prints=True)
def pipeline(url: str):
    raw = fetch_data(url)
    cleaned = clean(raw)
    return cleaned
```

And you get for free:
- Live dashboard at `localhost:4200` showing every run
- Automatic retries with configurable backoff
- State tracking: `Pending → Running → Completed / Failed / Retrying`
- Full logs per task
- Cancel a run mid-flight

### What Prefect is NOT

- Not a compute resource allocator — it doesn't know about CPUs, GPUs, or nodes
- Not a replacement for Slurm — it orchestrates *what* to run; Slurm manages *where* and *on what*

---

## 3. How They Work Together

### The complementary roles

```
┌─────────────────────────────┐    ┌─────────────────────────────┐
│          PREFECT            │    │           SLURM             │
│  "What to do, in what order"│    │  "Where to run it,          │
│                             │    │   on what hardware"         │
│  - Task ordering            │    │  - Node allocation          │
│  - Retries on failure       │    │  - CPU/GPU/memory limits     │
│  - State tracking           │    │  - Fair-share queuing       │
│  - Live dashboard           │    │  - Job accounting           │
└──────────────┬──────────────┘    └──────────────┬──────────────┘
               │                                   │
               └─────────── work together ─────────┘
               Prefect knows the plan;
               Slurm provides the machines to execute it
```

### The integration pattern used in this project

There are multiple ways to connect Prefect and Slurm. This project uses the simplest and most portable one:

> **Prefect tasks submit jobs to Slurm over HTTP and poll for results.**

```
Prefect flow (running on login node)
    │
    ├── setup_job()     → validate inputs locally
    ├── submit_job()    → POST /jobs to Slurm    (retry ×3 if it fails)
    ├── poll_status()   → GET /jobs/{id} every 2s (retry ×5 on errors)
    └── collect_result()→ GET /jobs/{id}/output
```

Prefect acts as a project manager: it submits work orders to Slurm, checks in periodically, and handles errors. Slurm acts as the contractor: it runs the actual computation on cluster hardware.

---

## 4. The Demo Design

### Why a mock Slurm server

The demo has zero access to a real HPC cluster. Rather than using a completely different tool (like replacing Slurm with Dask or a local task queue), the demo builds a **mock Slurm server** — a FastAPI application that speaks the same HTTP API as a real Slurm REST interface, using real Slurm vocabulary (`PENDING`, `RUNNING`, `COMPLETED`, integer job IDs).

This matters because the Prefect flow code (`flow.py`, `tasks.py`, `slurm_client.py`) is written against the Slurm API shape — not against any mock-specific contract. Pointing it at a real cluster later requires changing one URL.

### The four components

```
Your Laptop
┌──────────────────────────────────────────────────────────┐
│                                                          │
│  :4200  Prefect Server + UI                              │
│         tracks every flow run, task state, log           │
│                                                          │
│  Prefect Worker                                          │
│         executes quantum_hpc_job flow:                   │
│         setup → submit → poll → collect                  │
│              │ HTTP calls         ▲ HTTP responses       │
│              ▼                    │                      │
│  :8001  Mock Slurm Server                                │
│         FastAPI app pretending to be a Slurm cluster     │
│         ThreadPoolExecutor runs jobs in parallel threads │
│         Each job: prepare → execute → finalize           │
│         Writes artifacts: circuit.json, result.json,     │
│                           output.json, steps.log         │
│                                                          │
│  :8002  Dashboard UI                                     │
│         Job submission form                              │
│         Live queue table (htmx, refreshes every 3s)      │
│         Pipeline diagram with animated state overlays    │
│         Live log stream (SSE)                            │
│         Quantum measurement histogram (Chart.js)         │
│                                                          │
└──────────────────────────────────────────────────────────┘
```

### The job payload — quantum circuits

The job payload is a **quantum circuit** from the Quapp project. A user submits parameters like `qubit_number`, `shots` (number of measurement repetitions). The mock Slurm executor:

1. **prepare** — calls `processing(payload)` to build a quantum circuit, saves `circuit.json`
2. **execute** — runs the circuit on Qiskit's `AerSimulator`, saves `result.json`
3. **finalize** — calls `post_processing(result)` to extract measurement counts, saves `output.json`

The expected output is a histogram like `{"00": 512, "11": 512}` — a Bell state (roughly 50/50 between `00` and `11`), which is a classic quantum computing demonstration.

### Concurrency

Multiple jobs can run simultaneously. Each job runs in its own thread (mock Slurm) and its own Prefect flow run (orchestration layer). The Prefect UI shows all runs independently with their own state timelines.

### Error handling and cancellation

| What goes wrong | What you see |
|-----------------|--------------|
| Bad handler path | Form error banner, no job created |
| Mock Slurm unreachable | Retry arc animates in diagram (×3) |
| `processing()` raises | Prepare node turns red with hover error |
| AerSimulator crashes | Execute node turns red |
| Poll timeout exceeded | TIMEOUT terminal state activates |
| User clicks Cancel | Job → CANCELLED, worker stops between steps cleanly |

---

## 5. Simple Terminology Reference

| Term used in this project | What it actually means |
|---------------------------|------------------------|
| **Mock Slurm** | A local FastAPI server that pretends to be a Slurm cluster |
| **Job** | One quantum circuit submission — has an integer ID, moves through states |
| **Flow run** | Prefect's name for one execution of the `quantum_hpc_job` pipeline |
| **Task** | One step inside the flow: `setup_job`, `submit_job`, `poll_status`, `collect_result` |
| **Step** | Inside mock Slurm: one of the three execution phases (prepare / execute / finalize) |
| **SSE** | Server-Sent Events — how the dashboard gets live log updates without polling |
| **htmx** | Frontend library that refreshes page fragments without a full page reload |
| **Artifact** | Files saved to `jobs/{id}/` on disk: the circuit, result, output, and log |
| **Bell state** | The quantum output we expect: roughly 50% `00`, 50% `11` — proves entanglement |

---

## 6. Demo vs Real HPC — What Transfers, What Changes

This is the key question: if the demo works locally, how much of it applies to a real Slurm cluster?

### What transfers directly (zero or minimal change)

| Demo component | Real HPC equivalent | Change needed |
|----------------|---------------------|---------------|
| `prefect_flow/flow.py` | Same file | None — the flow logic is Slurm-agnostic |
| `prefect_flow/tasks.py` | Same file | None — tasks call `slurm_client.py`, not Slurm directly |
| `prefect_flow/slurm_client.py` | Point at real Slurm REST API | Change base URL from `localhost:8001` to real cluster endpoint |
| Retry logic (`×3`, `×5`, backoff) | Same behaviour | None — Prefect handles this regardless of backend |
| Cancel via `DELETE /jobs/{id}` | Real Slurm REST `DELETE /slurm/v0.0.40/job/{id}` | URL format only |
| Prefect UI at `:4200` | Same — Prefect Server stays on login node | None |
| Dashboard at `:8002` | Same — reads from Prefect API + Slurm API | Change Slurm base URL |

### What changes on a real cluster

| Demo assumption | Real HPC reality | What to adapt |
|-----------------|------------------|---------------|
| Jobs run as Python threads on one machine | Jobs run as OS processes on separate compute nodes | The executor (`executor.py`) is replaced by the real Slurm scheduler — you only need a valid job script |
| Artifacts written to `jobs/` on local disk | Compute nodes write to a shared NFS filesystem | Paths need to point to shared storage (e.g. `/scratch/jobs/{id}/`) |
| Mock Slurm REST API (FastAPI, custom) | Real Slurm REST API (slurmrestd) or `sbatch`/`squeue` CLI calls | If using CLI: replace HTTP calls in `slurm_client.py` with `subprocess.run(["sbatch", ...])` |
| No queue wait — jobs start immediately | Real queue — jobs may wait minutes to hours | `poll_status()` already handles this; just adjust polling interval and `max_poll_seconds` |
| Concurrency = thread pool size | Concurrency = cluster capacity (can be hundreds of nodes) | No code change — Slurm handles scheduling automatically |
| No authentication | Real clusters require SSH keys, LDAP, or Kerberos | Add auth headers or run Prefect worker on a node with cluster access |

### The migration path

```
Phase 1 (now):     Demo on laptop
                   Mock Slurm ← HTTP → Prefect flow
                   Proves the orchestration pattern works

Phase 2 (next):    Real cluster, CLI integration
                   Replace slurm_client.py HTTP calls
                   with subprocess sbatch/squeue calls
                   Everything else unchanged

Phase 3 (future):  Real cluster, REST API integration
                   Point slurm_client.py at slurmrestd
                   Shared filesystem for artifacts
                   Prefect worker runs on login node
```

### What the demo does NOT prove

- **Resource sizing** — threads don't have memory/CPU limits; real jobs can OOM-kill
- **Queue wait behaviour** — mock Slurm starts jobs instantly; real clusters have variable wait times
- **Network isolation** — compute nodes on real clusters may not have outbound internet access (affects Prefect server communication)
- **Walltime enforcement** — the mock has no `--time` limit; real jobs get hard-killed at walltime

### Component isolation — why portability is guaranteed

The spec enforces strict dependency boundaries between components:

```
mock_slurm/     knows nothing about Prefect or Dashboard
                ↕ HTTP only (localhost:8001)
prefect_flow/   only talks to Mock Slurm via slurm_client.py
                ↕ Prefect API (localhost:4200)
dashboard/      reads from Mock Slurm + Prefect API
                never imports flow code directly
run_demo.py     zero business logic — subprocess only
```

This means each layer can be swapped independently:
- Replace `mock_slurm/` with a real Slurm endpoint → `prefect_flow/` and `dashboard/` are untouched
- Replace `prefect_flow/` with a different orchestrator → `mock_slurm/` and `dashboard/` are untouched
- Replace `dashboard/` with a different frontend → nothing else changes

The portability claim ("one URL change") is structurally enforced, not just a promise.

---

## 7. Summary

| Question | Answer |
|----------|--------|
| What is Slurm? | A queue manager that allocates cluster hardware to batch jobs |
| What is Prefect? | A workflow orchestrator that tracks multi-step Python pipelines |
| How do they combine here? | Prefect submits jobs to Slurm over HTTP, polls for completion, handles retries |
| Is there autoscaling? | No — this demo uses a fixed thread pool; each job gets whatever the machine has |
| Is there a real cluster? | No — a local FastAPI mock server simulates Slurm's API with real vocabulary |
| Can this run on a real cluster? | Yes — change one URL in `slurm_client.py`; all flow logic transfers unchanged |
| What is the quantum part? | The job payload: a Qiskit circuit that runs on a simulator, producing a Bell state histogram |
| What is the demo's real purpose? | Prove the Prefect+Slurm orchestration pattern works, and prototype the Quapp job UI |

---

## 8. The Quapp Connection

This is not a generic "hello world" demo. The job payload is the **actual `handler.py`** from the Quapp project — unchanged, imported as-is.

### What `handler.py` does

The Quapp handler defines two functions that the executor calls in sequence:

```
processing(payload)       → builds a QuantumCircuit from user parameters
                            e.g. qubit_number=2, shots=1024
                            output: circuit.json (QPY serialised, base64)

post_processing(result)   → extracts measurement counts from the Aer result
                            output: output.json  e.g. {"00": 512, "11": 512}
```

The `execute` step in between is handled by the mock Slurm executor itself (`AerSimulator.run()`), mirroring what a real quantum backend would do on an HPC node.

### Why using the real handler matters

| If we used a fake handler | Because we use the real handler |
|---------------------------|----------------------------------|
| Proves the orchestration pattern | Proves the orchestration pattern **AND** |
| — | the actual Quapp pipeline runs correctly end-to-end |
| — | the output format matches Quapp's expected schema |
| — | the dashboard renders real Quapp output, not synthetic data |
| — | frontend team sees actual histogram shapes, not placeholders |

### The proof signal: Bell state histogram

The standard test payload submits a 2-qubit Bell circuit:

```json
{
  "qubit_number": 2,
  "qubit_name": "q",
  "classical_bit_number": 2,
  "classical_bit_name": "c",
  "shots": 1024
}
```

Expected `output.json`:
```json
{"00": ~512, "11": ~512}
```

This is the canonical quantum entanglement result: measuring two entangled qubits always gives either both `0` or both `1` — never `01` or `10`. If the histogram shows this 50/50 split, the entire pipeline (circuit build → simulation → post-processing → JSON output → dashboard render) is verified correct in one shot.

### `importlib.reload()` — live design iteration

The executor calls `importlib.reload(handler_module)` at the start of every job — not just once at server startup. This means:

1. Edit `handler.py` (change circuit design, update post-processing logic)
2. Submit a new job from the dashboard
3. The new code runs — no server restart needed

For the Quapp team iterating on the handler, this is the equivalent of a hot-reload development loop. It's not a convenience; it's a deliberate design choice to make the demo a usable design platform.

---

## 9. What This Demo Proves

The spec defines 10 verification tests. Each maps to a specific claim about the system:

| Claim | Test | How it's verified |
|-------|------|-------------------|
| All components start and reach healthy state | 1 | `run_demo.py` ready banner; all ports reachable |
| Dashboard correctly reflects system state | 2 | All 4 arch nodes show green/blue; empty queue on fresh start |
| Full happy-path pipeline works end-to-end | 3, 4 | Job progresses PENDING → RUNNING → COMPLETED; diagram animates |
| Quantum output is correct | 5 | Bell state histogram: `00 ≈ 50%`, `11 ≈ 50%`; JSON matches Quapp format |
| Prefect catches pre-submission errors cleanly | 6 | Bad handler path → form error banner; no orphaned job row in queue |
| Cancel mid-job leaves system in clean state | 7 | Job → CANCELLED; Prefect flow ends without hanging; worker stops between steps |
| Concurrent jobs are fully independent | 8 | 3 simultaneous submissions each get own flow run, own artifacts, own diagram |
| Handler hot-reload works without restart | 9 | Edit `handler.py` → resubmit → new logic executes in next job |
| Artifacts are persisted correctly on disk | 10 | `jobs/{id}/` contains `circuit.json`, `result.json`, `output.json`, `steps.log` |

### What "proved" means in this context

Each passing test is evidence that the architectural approach — Prefect orchestrating a Slurm-shaped API, with a real handler payload, surfaced through an SSE-driven dashboard — works as a foundation for the production Quapp pipeline.

Failing any of tests 3–8 would indicate a gap that must be resolved before attempting a real cluster deployment. Tests 9–10 are specific to Quapp's development workflow requirements.

---

## 10. Dashboard as UI Prototype

The dashboard at `:8002` has a dual role: it is both a monitoring tool for the demo and a **direct prototype of the Quapp job submission and monitoring UI**. The frontend team should treat each panel as a design artifact, not a debugging aid.

### Panel A — System architecture with live health

```
[ Mock Slurm :8001 ]  [ Prefect Server :4200 ]
[ Prefect Worker   ]  [ Dashboard :8002      ]
     each with: ● green (healthy) / ● red (down)
     refreshes every 3s via htmx
```

**Quapp equivalent**: The production system status view — showing which backend services are reachable before a user attempts to submit a job.

### Panel B — Job submission form + live queue

```
┌─────────────────────────────────────────┐
│ Handler path: [src/test/handler.py    ] │
│ Payload JSON: [{                      ] │
│               [  "qubit_number": 2    ] │
│               [}                      ] │
│ Device:       [aer_simulator ▼        ] │
│ Shots:        [1024                   ] │
│                              [ Submit ]  │
└─────────────────────────────────────────┘
┌────┬──────────┬─────────┬──────────┬──────────────┐
│ ID │ Handler  │ Status  │ Elapsed  │ Actions      │
├────┼──────────┼─────────┼──────────┼──────────────┤
│ 1  │ handler  │ RUNNING │ 0:00:12  │ View  Cancel │
│ 2  │ handler  │ PENDING │ 0:00:03  │ View  Cancel │
└────┴──────────┴─────────┴──────────┴──────────────┘
```

**Quapp equivalent**: The primary job submission interface. The form fields map directly to Quapp's job parameters. The queue table is the operator's live view of what is running.

### Panel C — Pipeline diagram with live state overlays (centrepiece)

This is the most important design artifact in the demo.

```
  setup_job ──► submit_job ──► poll_status ──► collect_result
                 ↑ retry ×3     ↑ retry ×5
                                │
                          CANCELLED ──┤
                          FAILED  ────┤
                          TIMEOUT ────┘
```

State is rendered live via SSE:

| Visual element | Meaning |
|----------------|---------|
| Solid green arrow trail | Steps that have completed — grows left to right |
| Blue dashed arrow | Currently active transition |
| Dim arrows | Steps not yet reached |
| Dashed retry arcs above node | Retry attempts in progress (×3 or ×5) |
| Downward paths to terminal nodes | Abnormal exit routes (cancel, fail, timeout) |
| Hover tooltip on any node | Status, duration, error message if failed |

**Quapp equivalent**: The job detail monitoring screen. This is exactly what a Quapp operator needs to see when a quantum job is running on an HPC cluster — which step is active, whether it is retrying, and why it failed if it did.

### Panel D — Step cards + live log stream

```
┌─────────────────────────────────────┐
│ prepare   ● COMPLETED   0:00:02     │
│ execute   ● RUNNING     0:00:08...  │
│ finalize  ○ PENDING     —           │
├─────────────────────────────────────┤
│ LIVE LOG                            │
│ [10:42:01] prepare: loaded handler  │
│ [10:42:02] prepare: circuit built   │
│ [10:42:03] execute: starting sim... │
│ ▌                                   │  ← SSE stream, tailing steps.log
└─────────────────────────────────────┘
```

**Quapp equivalent**: The step drill-down view. When a job is stuck or failing, the operator needs to see exactly which sub-step is active and read the raw log output in real time — not poll a page manually.

### Panel E — Histogram + raw JSON output

```
  counts
  600 │
  512 │  ████
  400 │  ████          ████
  200 │  ████          ████
    0 └──"00"──────────"11"──
```

```json
{
  "00": 512,
  "11": 512
}
```

**Quapp equivalent**: The result visualisation screen. The histogram renders directly from `output.json` — the same file Quapp's post-processing step produces. If this panel shows the correct Bell state distribution, the entire output pipeline is verified.

---

## 11. Key Design Decisions

Seven deliberate choices were made that elevate this from a throwaway prototype to a portable, provable foundation:

| Decision | What it does | Why it matters |
|----------|-------------|----------------|
| **Slurm-authentic API shapes** | Integer job IDs, real status strings (`PENDING`, `RUNNING`, etc.) | `prefect_flow/` is portable to a real cluster — one URL change, nothing else |
| **Disk-persisted artifacts** | `circuit.json`, `result.json`, `output.json`, `steps.log` written per job | Output survives crashes; matches real HPC artifact pattern; SSE log stream has a real source |
| **`importlib.reload()` per job** | Handler re-imported fresh for every submission | Edit handler.py, resubmit, see result immediately — live iteration without restart |
| **Prefect retry + exponential backoff** | `submit_job` ×3, `poll_status` ×5, backoff configured | Demonstrates Prefect's core value concretely — not just "retries exist" but the exact behaviour under failure |
| **Cancel wired end-to-end** | `DELETE /jobs/{id}` → thread flag → Prefect detects `CANCELLED` → flow ends cleanly | Proves the full control loop, not just the happy path |
| **Concurrent job support** | `ThreadPoolExecutor` + independent Prefect flow runs per job | Proves the architecture handles real-world multi-user submission, not just single-job demos |
| **Real `handler.py` as payload** | Quapp's production handler used unchanged | Output is real Quapp data, not synthetic — dashboard renders actual production results |
