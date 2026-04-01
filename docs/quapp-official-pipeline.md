# Current State: Quapp Handler Processor (quapp-qiskit + qapp-common)

## Overview

The Quapp handler processor is a **two-library system**:

| Library | Role |
|---------|------|
| `qapp-common` (`quapp_common`) | Abstract framework — defines the pipeline skeleton, job management, HTTP callbacks, DTOs, logging |
| `quapp-qiskit` (`quapp_qiskit`) | Qiskit SDK plugin — provides concrete implementations for all abstract hooks using Qiskit/Aer/IBM Runtime |

The public API exposed to handler authors is a single entry point:

```python
from quapp_qiskit import QiskitHandlerFactory

QiskitHandlerFactory.create_handler(event, circuit_preparation_fn, post_processing_fn)
```

The caller provides:
- `event` — platform request envelope (device, provider, auth, job ID, etc.)
- `circuit_preparation_fn()` → `QuantumCircuit` — user builds the circuit
- `post_processing_fn(result)` → `dict` — user processes raw job results

---

## Architecture: 5 Layers

```
┌─ LAYER 1: HandlerFactory ─────────────────────────────────────┐
│  QiskitHandlerFactory.create_handler(event, prep_fn, post_fn) │
│  Routes on event.providerJobId:                               │
│    None   → InvocationHandler  (new job)                      │
│    set    → JobFetchingHandler (poll existing job)            │
└───────────────────────────────────────────────────────────────┘
          ↓                              ↓
┌─ LAYER 2a: Handler ──────┐  ┌─ LAYER 2b: Handler ────────────┐
│  InvocationHandler       │  │  JobFetchingHandler            │
│  .handle():              │  │  .handle():                    │
│   parse → InvocationReq  │  │   parse → JobFetchingReq       │
│   create QiskitInvocation│  │   create QiskitJobFetching     │
│   .submit_job(fns)       │  │   .fetch(post_fn)              │
└──────────────────────────┘  └────────────────────────────────┘
          ↓
┌─ LAYER 3: Component/Backend ─────────────────────────────────┐
│  QiskitInvocation                                            │
│    _create_provider()  → QiskitProviderFactory               │
│    _create_device()    → QiskitDeviceFactory                 │
│    _export_circuit()   → QiskitCircuitExportTask (async)     │
│    _get_qubit_amount() → reads circuit.num_qubits            │
│                                                              │
│  QiskitJobFetching (IBM Quantum only)                        │
│    _collect_provider() → IbmQuantumProvider                  │
│    _retrieve_job()     → provider.job(job_id)                │
│    _get_job_status()   → job.status()                        │
│    _get_job_result()   → raw job object                      │
└──────────────────────────────────────────────────────────────┘
          ↓
┌─ LAYER 4: Factories ─────────────────────────────────────────┐
│  QiskitProviderFactory  →  routes ProviderTag → Provider     │
│  QiskitDeviceFactory    →  routes ProviderTag + Sdk → Device │
└──────────────────────────────────────────────────────────────┘
          ↓
┌─ LAYER 5: Models ────────────────────────────────────────────┐
│  Providers                 Devices                           │
│  QappQiskitProvider        QappQiskitDevice                  │
│  IbmQuantumProvider        IbmQuantumDevice                  │
│  IbmCloudProvider          IbmCloudDevice                    │
│  OqcCloudProvider          OqcCloudDevice                    │
│  RikenProvider             RikenDevice                       │
└───────────────────────────────────────────────────────────────┘
```

---

## Pipeline: 5 Stages (Invocation Flow)

Each stage reports `on_start` / `on_done` / `on_error` HTTP callbacks to the platform backend.

```
PREPARATION
  ├─ on_start  → PATCH backend
  ├─ circuit_preparation_fn(payload)  → QuantumCircuit
  └─ on_done   → PATCH backend

EXECUTION
  ├─ on_start  → PATCH backend
  ├─ device._create_job(circuit, options)
  │    ├─ transpile(circuit, backend)
  │    └─ backend.run(circuit, shots=...) / SamplerV2 / REST submit
  └─ on_done   → PATCH backend

ANALYSIS
  ├─ on_start  → PATCH backend
  ├─ _produce_histogram_data(job_result)  → counts dict
  ├─ _get_provider_job_id(job)
  ├─ _get_job_status(job)
  ├─ _calculate_execution_time(job_result)
  ├─ _get_shots(job_result)
  └─ on_done   → PATCH backend

FINALIZATION
  ├─ on_start  → PATCH backend
  ├─ post_processing_fn(result)  → user-defined dict
  └─ on_done   → PATCH backend

PROMISE  (async, fire-and-forget if callback URL set)
  └─ PostProcessingTask → PATCH callback URL with final result
```

Defined in `qapp-common`: `component/backend/invocation.py`, `model/device/device.py`

---

## Supported Providers & Devices

| ProviderTag | Provider class | Device class | Backend mechanism |
|-------------|---------------|--------------|-------------------|
| `QUAO_QUANTUM_SIMULATOR` | `QappQiskitProvider` | `QappQiskitDevice` | Qiskit Aer — `device.run()` |
| `IBM_QUANTUM` | `IbmQuantumProvider` | `IbmQuantumDevice` | SamplerV2 via `QiskitRuntimeService(channel=ibm_quantum)` |
| `IBM_CLOUD` | `IbmCloudProvider` | `IbmCloudDevice` | SamplerV2 + polling loop (5 s interval) |
| `OQC_CLOUD` | `OqcCloudProvider` | `OqcCloudDevice` | QASM2 export + `OQCClient.QPUTask` |
| `RIKEN` | `RikenProvider` | `RikenDevice` | Custom REST API + polling loop (5 s interval) |

---

## Async Subsystems

### 1. Circuit Export (fire-and-forget)
```
QiskitInvocation._export_circuit(circuit)
  → QiskitCircuitExportTask submitted to circuit_exporting_pool (10 threads)
       ├─ _transpile_circuit(): get provider backend → transpile(circuit, backend)
       │    (OQC skips transpilation)
       └─ Upload SVG/ZIP to platform via PATCH
```

### 2. Async Invocation Task
`AsyncInvocationTask` (qapp-common) wraps the entire handler in Starlette's `run_in_threadpool`, returning an **immediate JSON response** with `Success(job_data)` while the job runs in background (20-thread pool: `circuit_running_pool`).

### 3. Post-Processing Task
`PostProcessingTask` runs `post_processing_fn` and PATCHes the result to the backend, decoupled from the main pipeline thread.

---

## Job Management

`JobManager` (qapp-common: `component/backend/job_manager.py`):
- Cross-process registry using `multiprocessing.Manager`
- Stores `job_id → {status, meta, updated_at}`
- Pub-sub via `Queue` for status change subscribers
- Terminal states (`DONE`, `FAILED`) are **immutable** — cannot be overwritten
- Every `Request` object auto-registers itself with `JobManager` on creation

---

## Request / Response Model

### Incoming request fields (InvocationRequest)
| Field | Purpose |
|-------|---------|
| `job_id` | Platform job identifier |
| `input` | User payload (passed to `circuit_preparation_fn`) |
| `shots` | Number of circuit executions |
| `device_name` | Target backend device |
| `provider_tag` | Which provider (IBM_QUANTUM, etc.) |
| `sdk` | SDK type (QISKIT, etc.) |
| `provider_authentication` | API tokens / credentials |
| `callback_url` | on_start / on_done / on_error URLs per stage |
| `export_url` | Where to upload circuit SVG/ZIP |
| `project_header` / `workspace_header` | Custom HTTP headers |

### Response envelope (JobResponse)
```python
JobResponse(
    status=StatusCode.DONE,          # 0=done, 1=error, 2=polling
    result=...,                       # post_processing_fn output
    histogram=...,                    # counts dict
    provider_job_id=...,              # vendor job ID
    job_status=...,                   # vendor status string
    execution_time=...,               # ms
    shots=...,                        # actual shot count used
    qubit_amount=...,                 # number of qubits
    circuit_depth=...,                # (export only)
)
```

---

## Logging

Uses **loguru** with a `job_logger(job_id)` factory that returns a logger bound to the specific job ID. Each log line includes the job ID for cross-job tracing. Configured in `qapp-common: config/logging_config.py`.

---

## Handler Contract (for handler authors)

```python
def circuit_preparation_fn() -> QuantumCircuit:
    """
    Receives no arguments.
    Payload is available via request context.
    Must return a QuantumCircuit.
    """

def post_processing_fn(result) -> dict:
    """
    Receives the raw job result object (Qiskit/vendor-specific).
    Must return a JSON-serializable dict.
    """
```

> Note: `circuit_preparation_fn` receives no arguments in the main system — the request data (payload, shots, device) is accessed via the request context, not passed directly as a parameter.

---

## Key Files Reference

| Path | Purpose |
|------|---------|
| `quapp_qiskit/__init__.py` | Public API: exports `QiskitHandlerFactory` |
| `quapp_qiskit/factory/qiskit_handler_factory.py` | THE router — routes event to handler |
| `quapp_qiskit/factory/qiskit_provider_factory.py` | ProviderTag → Provider |
| `quapp_qiskit/factory/qiskit_device_factory.py` | ProviderTag+Sdk → Device |
| `quapp_qiskit/handler/invocation_handler.py` | New job submission handler |
| `quapp_qiskit/handler/job_fetching_handler.py` | Existing job polling handler |
| `quapp_qiskit/component/backend/qiskit_invocation.py` | Core orchestration (108 lines) |
| `quapp_qiskit/component/backend/qiskit_job_fetching.py` | IBM job fetch logic |
| `quapp_qiskit/async_tasks/qiskit_circuit_export_task.py` | Async circuit export |
| `quapp_common/component/backend/invocation.py` | Abstract 5-stage pipeline |
| `quapp_common/component/backend/job_manager.py` | Cross-process job registry |
| `quapp_common/model/device/device.py` | Abstract device pipeline |
| `quapp_common/data/request/invocation_request.py` | Request DTO |
| `quapp_common/util/response_utils.py` | Response builders |
