# Quapp — Suggestions for a Better Quantum Cloud/HPC Middle-Man Platform

> Report wrote: 2026-03-27
> Topic: Minor suggestion from the old quapp-local handler processor

Based on the current Prefect+Slurm architecture analysis. These are prioritized improvements for evolving Quapp from a local demo into a production-grade quantum cloud/HPC broker.

---

## Current Architecture Pain Points

| Pain Point | Root Cause | Impact |
|---|---|---|
| Locked to Qiskit/Aer | Handler returns `QuantumCircuit` directly | Can't target IBM QPU, AWS Braket, Azure Quantum without rewriting handlers |
| Mock Slurm only | HTTP API shape doesn't match real `slurmrestd` | Migration to real HPC requires `slurm_client.py` rewrite |
| No provider routing | Single `device` string passed as-is | No cost/queue/fidelity optimization |
| Disk-based job store | `jobs/{id}/` directories | No query, no history, no multi-node sharing |
| AerSimulator thread lock | `_AER_LOCK` in executor | Serializes all quantum jobs, no real concurrency |
| No auth/tenancy | Any user can see all jobs | Not multi-user |

---

## 1. Provider Abstraction Layer (Highest Priority)

**Problem:** Handlers return a Qiskit `QuantumCircuit`. This couples the entire pipeline to Qiskit and Aer.

**Suggestion:** Introduce a **provider plugin interface** that decouples circuit representation from execution backend.

```
Handler (user code)
    ↓ returns QuantumCircuit or OpenQASM3 string
Circuit Adapter (normalize to OpenQASM3)
    ↓
Provider Router (select backend)
    ↓
Provider Plugin (translates + submits)
    ├── AerSimulatorPlugin  (local, for dev)
    ├── IBMQuantumPlugin    (via qiskit-ibm-runtime)
    ├── AWSBraketPlugin     (via amazon-braket-sdk)
    ├── AzureQuantumPlugin  (via azure-quantum)
    └── IonQPlugin          (via ionq-sdk)
```

**Interface contract:**

```python
class ProviderPlugin(ABC):
    @abstractmethod
    def submit(self, circuit: str, shots: int, device: str) -> str:
        """Submit circuit (OpenQASM3). Return provider job ID."""

    @abstractmethod
    def status(self, job_id: str) -> JobState:
        """Poll job state."""

    @abstractmethod
    def result(self, job_id: str) -> dict:
        """Fetch raw result counts."""

    @abstractmethod
    def cancel(self, job_id: str) -> None: ...
```

**Handler contract change:** Handlers should return **OpenQASM3 strings** (or Qiskit circuits auto-converted via `qasm3.dumps(qc)`). This makes them provider-agnostic.

**Why this matters:** Right now migrating to IBM real hardware requires rewriting both the handler contract and `executor.py`. With this layer, handlers stay unchanged and only a new provider plugin needs writing.

---

## 2. Intelligent Job Router

**Problem:** `device` is a freeform string passed through with no routing logic.

**Suggestion:** A **job router** that selects the optimal backend at submission time based on configurable policies.

**Routing criteria:**

| Signal | Source | Use |
|---|---|---|
| Queue depth | Provider API / `squeue` | Avoid backed-up queues |
| Gate fidelity | Calibration data (IBM, IonQ publish this) | Route noise-sensitive circuits to best hardware |
| Cost per shot | Provider pricing | Minimize spend |
| Circuit size | `num_qubits`, `depth()` | Match hardware qubit count |
| Qubit connectivity | Hardware topology | Minimize SWAP overhead |
| Availability window | Maintenance schedules | Avoid downtime |

**Policy examples:**

```yaml
routing_policy: cheapest_available
fallback: aer_simulator
max_queue_depth: 50
min_fidelity: 0.99
```

**Implementation:** Runs as a lightweight service between dashboard submission and Prefect flow trigger. Adds `resolved_backend` to the job record before orchestration starts.

---

## 3. Real Slurm Integration + Hybrid Classical-Quantum Workflows

**Problem:** `slurm_client.py` talks to a mock HTTP API. Real Slurm uses `sbatch`/`squeue`/`sacct` CLI or `slurmrestd`.

**Suggestion A — CLI adapter (most portable):**

```python
class SlurmCLIClient:
    def submit(self, script_path: str) -> int:
        out = subprocess.check_output(["sbatch", "--parsable", script_path])
        return int(out.strip())

    def status(self, job_id: int) -> JobState:
        out = subprocess.check_output(["squeue", "-j", str(job_id), "-h", "-o", "%T"])
        return _map_slurm_state(out.strip())

    def result(self, job_id: int) -> dict:
        # Read output file written by the sbatch script
        return json.load(open(f"/scratch/jobs/{job_id}/output.json"))
```

**Suggestion B — Hybrid workflow:** Use Slurm for classical preprocessing on HPC, then submit quantum circuit to cloud QPU from inside the Slurm job.

```
Slurm job script:
  #!/bin/bash
  #SBATCH --nodes=1 --ntasks=4 --mem=32G

  python preprocess.py --input $DATA   # classical HPC step
  python submit_to_ibm.py --circuit output.qasm  # quantum cloud step
  python postprocess.py --result result.json  # classical HPC step
```

This pattern lets HPC handle big classical pre/post and quantum cloud handle QPU execution — the actual value proposition of a middle-man platform.

---

## 4. Persistent Job Database (Replace Disk Store)

**Problem:** Jobs are stored as `jobs/{id}/` directories. This breaks across multiple nodes, makes queries impossible, and has no retention policy.

**Suggestion:** Replace with **PostgreSQL + SQLAlchemy** (or SQLite for single-node dev).

**Schema (simplified):**

```sql
CREATE TABLE jobs (
    id          SERIAL PRIMARY KEY,
    user_id     UUID REFERENCES users(id),
    handler_hash VARCHAR(64),           -- SHA256 of handler source
    payload     JSONB,
    device      VARCHAR(64),
    shots       INTEGER,
    state       VARCHAR(20),
    submitted_at TIMESTAMPTZ,
    started_at   TIMESTAMPTZ,
    finished_at  TIMESTAMPTZ,
    provider_job_id VARCHAR(128),       -- IBM/Braket/IonQ native job ID
    output      JSONB,
    error       TEXT,
    cost_usd    NUMERIC(10,6)
);

CREATE TABLE steps (
    id          SERIAL PRIMARY KEY,
    job_id      INTEGER REFERENCES jobs(id),
    name        VARCHAR(32),
    state       VARCHAR(20),
    started_at  TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    log_path    TEXT
);
```

**Benefits:**
- Job history survives restarts
- Query by user, state, date, backend
- Metrics queries (`AVG(finished_at - started_at)` per provider)
- Multi-node Slurm workers share state
- Foundation for billing/quota enforcement

---

## 5. Result Caching

**Problem:** Identical circuits run multiple times wastefully. Quantum simulators are deterministic (for fixed seed); real QPU shots are expensive.

**Suggestion:** Cache by `(handler_hash, payload_hash, device, shots)`.

```python
cache_key = sha256(
    f"{handler_source}:{json.dumps(payload, sort_keys=True)}:{device}:{shots}"
).hexdigest()

if cache_hit := db.query_cache(cache_key):
    return cache_hit.output  # skip QPU entirely

result = run_on_provider(...)
db.store_cache(cache_key, result)
```

**Cache invalidation:** User can set `force_rerun=True` to bypass cache. Cache entries expire after TTL (configurable per provider — simulator results are valid forever; real hardware results reflect calibration state).

**Savings estimate:** If a user iterates on post-processing logic only (same circuit, same shots), result caching avoids 100% of QPU costs for those runs.

---

## 6. Authentication, Multi-Tenancy, and Quotas

**Problem:** No auth — any user sees all jobs, can cancel any job, has unlimited QPU access.

**Suggestion:** Add **API key auth** at the dashboard/API layer + per-user quotas enforced at submission.

**Quota model:**

```python
class UserQuota(BaseModel):
    user_id: UUID
    max_shots_per_job: int = 10_000
    max_jobs_per_day: int = 100
    max_concurrent_jobs: int = 5
    allowed_backends: list[str] = ["aer_simulator"]
    budget_usd_per_month: float = 0.0  # 0 = unlimited
```

**Auth flow:**
- Dashboard: session cookie via OAuth2 (institutional SSO like Keycloak/OIDC)
- REST API: Bearer token (API key in header)
- Prefect flow parameters: include `user_id` so job ownership is tracked from creation

**Job isolation:** All job queries in dashboard filtered by `user_id`. Admins see all jobs.

---

## 7. Async Callbacks / Webhooks (Replace Polling)

**Problem:** `poll_status` loops with 2-second sleep intervals. For long-running QPU jobs (IBM queue can be hours), this holds a Prefect task open the entire time, burning resources.

**Suggestion:** Switch to **webhook callbacks** for long jobs.

```
Prefect flow submits job → stores callback URL in job record
     ↓
Provider executes (could be 30 min to 8 hours)
     ↓
Provider calls callback URL (or Quapp polls on timer, not tight loop)
     ↓
Callback handler updates DB state → triggers result collection flow
```

**Implementation options:**
- **Polling with backoff:** Keep polling but use exponential backoff (2s → 10s → 60s → 5min)
- **Webhook receiver:** FastAPI endpoint that receives provider completion events (IBM Quantum supports this)
- **Prefect pause/resume:** Use `pause_flow_run()` to suspend the flow and resume it on callback

**Prefect pause/resume example:**

```python
@task
async def submit_and_suspend(job_def: dict) -> str:
    job_id = await submit_to_provider(job_def)
    await pause_flow_run(timeout=3600 * 8)  # resume via API when done
    return job_id
```

This frees the Prefect worker thread during QPU queue wait time.

---

## 8. Circuit Optimization Pipeline

**Problem:** Handlers submit raw circuits. No transpilation, noise-aware routing, or optimization before submission.

**Suggestion:** Add a **circuit optimization step** between handler output and provider submission.

```
handler.processing() → raw QuantumCircuit
    ↓
CircuitOptimizer
    ├── transpile(qc, backend, optimization_level=3)
    ├── noise_aware_routing (if calibration data available)
    ├── circuit depth reduction (merge gates, cancel inverses)
    └── qubit mapping to lowest-error physical qubits
    ↓
optimized QASM3 string → Provider
```

**Tools:**
- Qiskit transpiler (`optimization_level=3`) for general optimization
- `mapomatic` / `mthree` for noise-aware qubit selection on IBM hardware
- `pytket` (Cambridge Quantum) as provider-agnostic optimizer

**Metrics to track:** `original_depth`, `optimized_depth`, `original_gate_count`, `optimized_gate_count` — store in job record for analysis.

---

## 9. Cost Tracking and Budget Enforcement

**Problem:** No visibility into QPU spending. Real providers charge per shot (IBM: ~$0.00016/shot on Falcon, AWS Braket: $0.00035/task + $0.00035/shot).

**Suggestion:** Track cost at job level and enforce budget limits.

**Cost model:**

```python
PROVIDER_PRICING = {
    "ibm_quantum": {"per_shot": 0.00016, "per_task": 0.0},
    "aws_braket_sv1": {"per_task": 0.075, "per_shot": 0.0},
    "aws_braket_ionq": {"per_task": 0.30, "per_shot": 0.00035},
    "aer_simulator": {"per_shot": 0.0, "per_task": 0.0},
}

def estimate_cost(provider: str, shots: int) -> float:
    p = PROVIDER_PRICING[provider]
    return p["per_task"] + shots * p["per_shot"]
```

**Budget gates:**
1. **Pre-submission estimate** — show user estimated cost before job starts
2. **Monthly budget limit** — block submission if `sum(cost_usd) > budget_usd_per_month`
3. **Post-job actual cost** — record actual cost from provider invoice API

---

## 10. Observable, Structured Logging

**Problem:** `steps.log` is unstructured plaintext tailed via SSE. Hard to parse, filter, or alert on.

**Suggestion:** Structured JSON logs per step + integration with OpenTelemetry.

```json
{"ts": "2026-03-28T03:08:00Z", "job_id": 1003, "step": "execute",
 "event": "circuit_submitted", "provider": "ibm_quantum",
 "qubits": 2, "depth": 4, "shots": 1024}

{"ts": "2026-03-28T03:08:45Z", "job_id": 1003, "step": "execute",
 "event": "result_received", "duration_s": 44.2, "fidelity": 0.982}
```

**Benefits:**
- Dashboard can filter logs by level, step, event type
- Alerting on `FAILED` events via Grafana/PagerDuty
- Metrics: `execute_duration_s` histogram per provider
- Trace correlation: attach `trace_id` to connect Prefect flow → Slurm job → provider job

---

## 11. Proposed Architecture for v2

```
┌───────────────────────────────────────────────────────────────────┐
│                          USER LAYER                               │
│  Web UI (dashboard)  ·  REST API  ·  Python SDK                   │
│  Auth: OIDC / API keys   ·   Quota enforcement                    │
└────────────────────────────────┬──────────────────────────────────┘
                                 │
┌────────────────────────────────▼──────────────────────────────────┐
│                      ORCHESTRATION LAYER                           │
│  Prefect 3.x flows                                                │
│  ┌──────────────────────────────────────────────────────────────┐  │
│  │  submit_flow                                                 │  │
│  │    → validate_handler                                        │  │
│  │    → estimate_cost    (block if over budget)                 │  │
│  │    → optimize_circuit (transpile, noise-aware routing)       │  │
│  │    → route_job        (select provider/queue)                │  │
│  │    → submit_to_provider                                      │  │
│  │    → await_result     (pause/resume or backoff poll)         │  │
│  │    → post_process                                            │  │
│  │    → record_cost      (actual vs estimated)                  │  │
│  └──────────────────────────────────────────────────────────────┘  │
└──────┬────────────────────────────────────────────────┬────────────┘
       │ HPC path                                       │ Cloud QPU path
┌──────▼────────────┐                      ┌────────────▼────────────┐
│   HPC LAYER       │                      │  QUANTUM CLOUD LAYER    │
│  Real Slurm       │                      │                         │
│  (sbatch/squeue)  │                      │  ┌─────────────────┐    │
│  or slurmrestd    │                      │  │ IBMQuantumPlugin│    │
│                   │                      │  │ AWSBraketPlugin │    │
│  Classical pre-   │                      │  │ AzureQPlugin    │    │
│  processing on    │                      │  │ IonQPlugin      │    │
│  HPC nodes        │                      │  │ AerSimPlugin    │    │
│                   │                      │  └─────────────────┘    │
│  Quantum step     │─ ─ ─ ─ ─ ─ ─ ─ ─ ─ →│  (called from Slurm    │
│  submitted from   │                      │   job or directly)      │
│  inside sbatch    │                      │                         │
└───────────────────┘                      └─────────────────────────┘
                        │
┌───────────────────────▼──────────────────────────────────────────┐
│                      DATA LAYER                                   │
│  PostgreSQL: jobs, steps, users, quotas, costs, cache            │
│  Object store (S3/MinIO): circuits, results, large artifacts     │
│  OpenTelemetry → Grafana/Jaeger: traces, metrics, logs           │
└──────────────────────────────────────────────────────────────────┘
```

---

## 12. Environment Templates

**Problem:** There is no standard way for a handler author to declare which quantum SDK and provider libraries their handler needs. Today, all dependencies live in a single flat `requirements.txt`. Adding a handler that uses AWS Braket forces every user to install the Braket SDK even if they only ever use Qiskit. Pinned versions go stale silently.

**Suggestion:** A **quantum environment template system** — curated, versioned dependency stacks per provider, composable by users, and automatically maintainable.

### What a Template Is

A template is a YAML file that declares a named quantum environment:

```yaml
# templates/ibm-quantum.yaml
name: ibm-quantum
description: IBM Quantum via qiskit-ibm-runtime
python: ">=3.10"
packages:
  qiskit: ">=1.0,<2.0"
  qiskit-ibm-runtime: ">=0.20"
  qiskit-aer: ">=0.13"          # local fallback / simulation
extras:
  noise-models: ["qiskit-aer-gpu"]   # optional, GPU-accelerated noise sim
```

```yaml
# templates/aws-braket.yaml
name: aws-braket
description: Amazon Braket — gate-based and annealing devices
python: ">=3.10"
packages:
  amazon-braket-sdk: ">=1.80"
  amazon-braket-default-simulator-python: ">=1.23"
extras:
  pennylane: ["amazon-braket-pennylane-plugin"]
```

```yaml
# templates/pennylane-hybrid.yaml
name: pennylane-hybrid
description: PennyLane multi-backend (Qiskit + Braket + Lightning)
python: ">=3.10"
packages:
  pennylane: ">=0.35"
  pennylane-qiskit: ">=0.35"
  pennylane-braket: ">=1.25"
  pennylane-lightning: ">=0.35"   # fast C++ simulator
```

### Official Template Library

Quapp ships a curated set covering the major providers:

| Template slug | Targets |
|---|---|
| `aer-local` | Qiskit Aer only — dev/test, no cloud account needed |
| `ibm-quantum` | IBM Quantum (real hardware + Aer fallback) |
| `aws-braket` | Amazon Braket (SV1, TN1, IonQ, Rigetti, OQC) |
| `azure-quantum` | Azure Quantum (IonQ, Quantinuum, Rigetti) |
| `ionq` | IonQ direct API |
| `pennylane-hybrid` | PennyLane multi-backend |
| `cirq-google` | Cirq + Google Quantum AI |
| `qasm-only` | OpenQASM 3 tools only — provider-agnostic circuit authoring |

### User-Defined Templates

Users compose from official templates or write from scratch:

```yaml
# my-project/templates/my-hybrid-stack.yaml
name: my-hybrid-stack
description: IBM for superconducting, IonQ for trapped-ion, Aer for CI
extends:
  - ibm-quantum
  - ionq
packages:
  matplotlib: ">=3.8"            # result visualisation
  numpy: ">=1.26"
  my-internal-lib: ">=2.1.0"    # private PyPI index
private_index: https://pypi.myorg.com/simple
```

`extends` merges the parent template's packages before adding the local overrides. Conflicts (same package, different version constraint) are reported at resolve time, not silently overridden.

### Selecting a Template at Job Submission

The handler file declares its required template in a module-level docstring or a sidecar `.quapp.yaml`:

```python
# my_handler.py
"""quapp-template: ibm-quantum"""

from qiskit import QuantumCircuit
...
```

Or via sidecar:

```yaml
# my_handler.quapp.yaml
template: ibm-quantum
device: ibm_brisbane
shots: 4096
```

The platform reads this at `setup_job` time and ensures the target environment has the required packages before the job is dispatched to a provider. On a Slurm cluster, this maps to a pre-built `conda` environment or a container image tagged by template name.

### Version Maintenance — Staying Current

Each official template ships with a **freshness policy**:

```yaml
freshness:
  check: weekly              # how often to query PyPI for newer versions
  strategy: minor            # auto-accept minor/patch, flag major bumps
  notify: changelog          # emit changelog diff on version change
```

A CI job (or a Quapp-managed cron) runs weekly:
1. Queries PyPI for each pinned package — is there a newer minor/patch version?
2. If yes: opens a draft PR with the updated `yaml` + regenerated `requirements.{template}.txt`
3. CI runs the template's test suite against the new versions
4. If tests pass: auto-merges. If not: flags for manual review.

Users who `extends` an official template get the update automatically on next environment rebuild.

### Environment Resolution + Lock Files

Templates are resolved to lock files before use — reproducibility is non-negotiable for quantum experiments:

```bash
quapp env resolve ibm-quantum --out requirements.ibm-quantum.lock
```

The lock file pins every transitive dependency to an exact version and hash. Jobs always run against a lock file, never a floating template. The template is the human-editable source; the lock file is what actually installs.

```
ibm-quantum.yaml   (human editable — version ranges)
       ↓  quapp env resolve
ibm-quantum.lock   (machine-generated — exact versions + hashes)
       ↓  pip install -r
conda env / venv / container layer
```

### Integration with the Provider Plugin System

The environment template system works alongside Suggestion 1 (Provider Plugin interface):

- Each provider plugin declares its minimum template (e.g. `IBMQuantumPlugin` requires `ibm-quantum` template)
- The job router (Suggestion 2) checks that the resolved environment contains the packages needed for the selected provider before routing
- Container-based deployments build one image per template slug — the image is tagged `quapp-ibm-quantum:1.4.2` and cached in a registry

### On-Cluster Template Management

For real HPC environments:

```bash
# Pre-build all official template environments on the cluster
quapp env build --all --target /scratch/quapp-envs/

# Or build a specific template
quapp env build ibm-quantum --target /scratch/quapp-envs/ibm-quantum/

# Slurm job script prologue (generated automatically)
#SBATCH --comment="quapp-template=ibm-quantum"
source /scratch/quapp-envs/ibm-quantum/bin/activate
```

The Slurm adapter reads the `quapp-template` comment from the job record and inserts the correct `source` line into the generated `sbatch` script. Users never write environment activation code manually.

---

## Priority Roadmap

| Priority | Suggestion | Effort | Value |
|---|---|---|---|
| 🔴 P0 | Provider abstraction layer + plugin interface | M | Unlocks all real QPU targets |
| 🔴 P0 | Real Slurm integration (CLI adapter) | S | Core HPC use case |
| 🟠 P1 | Persistent DB (PostgreSQL) | M | Required for multi-user, history |
| 🟠 P1 | Auth + multi-tenancy | M | Required for production |
| 🟠 P1 | Environment templates + lock files | M | Required for multi-provider reproducibility |
| 🟡 P2 | Job router (queue/cost/fidelity) | L | Core middle-man value prop |
| 🟡 P2 | Async callbacks / pause-resume | M | Essential for long QPU queues |
| 🟡 P2 | Circuit optimization pipeline | M | Quality improvement |
| 🟡 P2 | User-defined + composable templates | M | Extensibility for custom stacks |
| 🟢 P3 | Result caching | S | Cost savings |
| 🟢 P3 | Cost tracking + budget enforcement | M | Required for multi-org deployment |
| 🟢 P3 | Structured logging + OpenTelemetry | M | Observability at scale |
| 🟢 P3 | Automated template freshness CI | S | Keeps provider SDKs current |

---

## Quick Wins (Can Do Now Without Architectural Changes)

1. **Exponential backoff in `poll_status`** — replace fixed 2s sleep with `min(2 ** attempt, 60)` seconds. Reduces load for long jobs immediately.
2. **Circuit conversion to OpenQASM3** — add `qasm3.dumps(qc)` in `executor.py` before Aer submission. Store `circuit.qasm` alongside `circuit.json`. Prepares for multi-provider.
3. **Job TTL + cleanup** — add a background task that deletes `jobs/{id}/` directories older than N days. Prevents unbounded disk growth.
4. **`s_` prefix fix upstream** — the `"s_"` key prefix workaround in the handler is a Quapp serialization bug. Document it and provide a helper: `counts_safe(counts_dict)` utility function so users don't have to remember it.
5. **Remove `_AER_LOCK`** — not needed if each job spawns a subprocess (`ProcessPoolExecutor`) instead of a thread. Processes don't share GIL or Aer's internal thread pool.
