# Design: Quapp Handler Processor Refactor

**Date:** 2026-04-01
**Status:** Draft — pending review
**Source docs:** `docs/proposal.md`, `docs/report_current.md`
**Ref reports:** `understand-handler/.claude/report/current_state.md`

---

## 1. Background

The Quapp handler processor (`qapp-common` + `quapp-qiskit`) is a two-library system that runs quantum jobs through a 5-stage pipeline across 5 hardware providers. It works correctly in production today.

The problems are not in the pipeline logic — they are in the **developer surface**:

- The handler contract (`circuit_preparation_fn`) is implicit and untyped
- The ANALYSIS stage does not capture the metadata researchers need to publish results
- Adding a new backend provider requires editing core factory source
- Async providers (IBM Cloud, RIKEN) use a fixed polling loop with no backoff or health signal
- All failure modes surface as a generic `Error` — no structured taxonomy

These five gaps affect all three user groups differently: researchers cannot reproduce experiments, students get no actionable error guidance, developers cannot extend the system without forking it.

---

## 2. Scope

**In scope:**
- Typed `HandlerContext` object passed to `circuit_preparation_fn`
- Extended ANALYSIS stage output (reproducibility metadata)
- Structured error taxonomy (6 typed exception classes)
- `BackendAdapter` plugin interface + `BackendRegistry`
- `PollStrategy` interface replacing hardcoded polling loops

**Out of scope:**
- Replacing `JobManager` or the multiprocessing pub-sub system
- Event bus (Kafka/Pulsar) — longer-horizon platform concern
- Changing the 5-stage pipeline structure
- Adding new provider implementations (IonQ, Quantinuum, etc.) — the plugin interface enables this but it is separate work

---

## 3. Current Architecture

```
LAYER 1  QiskitHandlerFactory
         create_handler(event, circuit_preparation_fn, post_processing_fn)
         routes on event.providerJobId → InvocationHandler / JobFetchingHandler

LAYER 2  Handler Contract
         circuit_preparation_fn()  ← no args, payload via implicit request context
         post_processing_fn(result) → dict  ← receives raw vendor object

LAYER 3  5-Stage Pipeline
         PREPARATION → EXECUTION → ANALYSIS → FINALIZATION → PROMISE
         each stage: on_start / on_done / on_error HTTP callbacks

         ANALYSIS produces:
           histogram, execution_time, shots, provider_job_id, job_status

LAYER 3b Error Handling
         Generic Error object on on_error — no type, no category, no recovery hint

LAYER 4  Provider Factories (closed)
         QiskitProviderFactory: switch(ProviderTag) — edit source to add backend
         QiskitDeviceFactory:   switch(ProviderTag + Sdk)

LAYER 4b Async Polling (IBM Cloud, RIKEN)
         Hardcoded 5s poll loop — no backoff, no heartbeat, can hang silently

LAYER 5  Response
         JobResponse: status, result, histogram, provider_job_id,
                      execution_time, shots, qubit_amount, circuit_depth
```

---

## 4. Proposed Architecture — After Refactor

### 4.1 Layer Overview

```
LAYER 1  QiskitHandlerFactory                          [unchanged]
         create_handler(event, prep_fn, post_fn)
         routes on event.providerJobId

LAYER 2  HandlerContext + Handler Contract             [modified]
         HandlerContext(input, shots, device_name,
                        provider_tag, job_id, callback_url)
         circuit_preparation_fn(ctx: HandlerContext) → QuantumCircuit
         post_processing_fn(result: QuappResult) → dict

LAYER 3  5-Stage Pipeline                              [ANALYSIS extended]
         PREPARATION → EXECUTION → ANALYSIS → FINALIZATION → PROMISE

         ANALYSIS now also produces:
           calibration_snapshot, transpiler_version, qubit_layout,
           circuit_depth_before, circuit_depth_after, swap_count

LAYER 3b Error Taxonomy                                [new — 6 typed classes]
         QuappError (base)
           ├── PreparationError
           ├── TranspilationError
           ├── ExecutionError
           ├── AnalysisError
           ├── PostProcessingError
           └── QuotaError

LAYER 4  BackendAdapter interface + BackendRegistry    [open plugin]
         register_backend(tag, AdapterClass) — no source changes needed
         Existing adapters become plugins:
           QappQiskitAdapter, IbmQuantumAdapter, IbmCloudAdapter,
           OqcCloudAdapter, RikenAdapter

LAYER 4b PollStrategy interface                        [replaces hardcoded loop]
         ExponentialBackoffPoller(max_poll_duration, on_heartbeat)
         FixedIntervalPoller  (legacy compat)

LAYER 5  JobResponse                                   [extended — additive]
         existing: status, result, histogram, provider_job_id,
                   execution_time, shots, qubit_amount
         new:      calibration_snapshot, transpiler_version, qubit_layout,
                   circuit_depth_before, circuit_depth_after, swap_count

         Async subsystems unchanged:
           AsyncInvocationTask (20-thread pool)
           CircuitExportTask   (10-thread pool)
           PostProcessingTask  (fire-and-forget)
           JobManager          (multiprocessing.Manager + pub-sub)
```

---

### 4.2 Component Detail

#### HandlerContext

```python
@dataclass
class HandlerContext:
    input:          Any        # user payload
    shots:          int
    device_name:    str
    provider_tag:   ProviderTag
    job_id:         str
    callback_url:   str | None
    # read-only — constructed by InvocationHandler from InvocationRequest
```

Replaces the implicit context access pattern. `InvocationHandler` constructs one instance per job and passes it to `circuit_preparation_fn`. No change to `InvocationRequest` or the event format.

`post_processing_fn` receives a `QuappResult` — a typed wrapper around the raw vendor result that also exposes all ANALYSIS fields:

```python
@dataclass
class QuappResult:
    raw:                  Any              # original vendor result object (unchanged)
    histogram:            dict
    execution_time:       int              # ms
    shots:                int
    provider_job_id:      str
    job_status:           str
    # new reproducibility fields:
    calibration_snapshot: dict | None
    transpiler_version:   str  | None
    qubit_layout:         list | None
    circuit_depth_before: int  | None
    circuit_depth_after:  int  | None
    swap_count:           int  | None
```

`raw` preserves full backward compatibility — handlers that access `result.counts()` or other vendor-specific methods continue to work via `result.raw`.

**Migration:** `circuit_preparation_fn()` → `circuit_preparation_fn(ctx: HandlerContext)`. Old zero-arg handlers can be wrapped with a backward-compat shim during transition:

```python
# shim for existing handlers during migration period
def _wrap_legacy(fn):
    if len(inspect.signature(fn).parameters) == 0:
        return lambda ctx: fn()
    return fn
```

---

#### Extended ANALYSIS Stage

All new fields are already accessible from the Qiskit runtime objects at the point ANALYSIS runs. This is a collection-and-forwarding change, not new computation.

| New field | Source |
|---|---|
| `calibration_snapshot` | `backend.properties()` — T1, T2, gate error, readout error per qubit |
| `transpiler_version` | `qiskit.__version__` / `qiskit_ibm_runtime.__version__` captured at transpile time |
| `qubit_layout` | `transpiled_circuit.layout.final_layout` — physical qubit mapping |
| `circuit_depth_before` | `circuit.depth()` before `transpile()` |
| `circuit_depth_after` | `transpiled_circuit.depth()` after `transpile()` |
| `swap_count` | `transpiled_circuit.count_ops().get('swap', 0)` |

For OQC (which skips transpilation): `circuit_depth_before == circuit_depth_after`, `swap_count = 0`, `qubit_layout = None`.

For RIKEN (custom REST): calibration_snapshot from the REST status response if available, else `None`.

---

#### Error Taxonomy

```python
class QuappError(Exception):
    stage:          str          # "preparation" | "execution" | "analysis" | ...
    message:        str
    recovery_hint:  str          # human-readable suggestion

class PreparationError(QuappError):   ...  # circuit_preparation_fn raised
class TranspilationError(QuappError): ...  # circuit incompatible with device topology
class ExecutionError(QuappError):     ...  # hardware timeout, device fault, poll exceeded
class AnalysisError(QuappError):      ...  # result parsing / metadata extraction failed
class PostProcessingError(QuappError):...  # post_processing_fn raised
class QuotaError(QuappError):         ...  # shot budget or API rate limit exceeded
```

Each `on_error` callback now serialises the typed exception — `stage`, `message`, and `recovery_hint` are forwarded to the platform. The platform can display `recovery_hint` directly to the user.

`post_processing_fn` authors can catch typed exceptions for recovery logic:

```python
def post_processing_fn(result: QuappResult) -> dict:
    try:
        return {"energy": extract_energy(result)}
    except ExecutionError as e:
        return {"error": e.message, "hint": e.recovery_hint}
```

---

#### BackendAdapter Plugin Interface

```python
class BackendAdapter(ABC):
    @abstractmethod
    def submit(self, circuit: QuantumCircuit, shots: int) -> JobHandle: ...

    @abstractmethod
    def poll(self, handle: JobHandle) -> JobStatus: ...

    @abstractmethod
    def fetch_result(self, handle: JobHandle) -> RawResult: ...

    @abstractmethod
    def get_calibration(self) -> CalibrationData | None: ...

    @abstractmethod
    def supports(self, feature: BackendFeature) -> bool: ...


class BackendRegistry:
    _registry: dict[str, type[BackendAdapter]] = {}

    @classmethod
    def register(cls, tag: str, adapter_cls: type[BackendAdapter]) -> None:
        cls._registry[tag] = adapter_cls

    @classmethod
    def get(cls, tag: str) -> BackendAdapter:
        if tag not in cls._registry:
            raise ValueError(f"No adapter registered for provider tag: {tag}")
        return cls._registry[tag]()
```

Existing provider classes (`IbmQuantumProvider`, `OqcCloudProvider`, etc.) become adapters by implementing `BackendAdapter`. `QiskitProviderFactory` and `QiskitDeviceFactory` are replaced by `BackendRegistry` lookups.

Registration happens at module load via `__init__.py` for the built-in adapters. External adapters register via Python entry-points (`importlib.metadata`) or explicit `BackendRegistry.register()` calls before `create_handler` is invoked.

---

#### PollStrategy Interface

```python
class PollStrategy(ABC):
    @abstractmethod
    def poll(
        self,
        handle: JobHandle,
        fetch_status: Callable[[JobHandle], JobStatus],
        on_heartbeat: Callable[[], None],
    ) -> JobStatus: ...


class ExponentialBackoffPoller(PollStrategy):
    def __init__(
        self,
        initial_interval: float = 5.0,
        max_interval:     float = 60.0,
        max_duration:     float = 3600.0,   # seconds; from InvocationRequest
        backoff_factor:   float = 1.5,
        heartbeat_every:  float = 30.0,
    ): ...


class FixedIntervalPoller(PollStrategy):
    """Backward-compatible replacement for current 5s loop."""
    def __init__(self, interval: float = 5.0, max_duration: float = 3600.0): ...
```

`IbmCloudDevice` and `RikenDevice` are updated to accept a `PollStrategy` (default: `ExponentialBackoffPoller`). `on_heartbeat` fires a lightweight PATCH to the platform so it knows the job is still in-flight.

`max_poll_duration` is surfaced as an optional field on `InvocationRequest` (default: 3600s). When exceeded, `ExecutionError` is raised with `recovery_hint = "Job timed out during polling. Retry or increase max_poll_duration."`.

---

## 5. Request Flow — End to End

```
1. create_handler(event, prep_fn, post_fn)
   └── routes on event.providerJobId → InvocationHandler

2. InvocationHandler
   └── parses InvocationRequest
   └── constructs HandlerContext(input, shots, device_name, ...)

3. AsyncInvocationTask
   └── returns Success(job_data) immediately to platform
   └── runs pipeline in background thread (circuit_running_pool)
   └── JobManager: job → IN_PROGRESS

4. PREPARATION stage
   ├── on_start → PATCH
   ├── circuit_preparation_fn(ctx: HandlerContext) → QuantumCircuit
   ├── CircuitExportTask (async): transpile → SVG/ZIP → PATCH export_url
   ├── on_done  → PATCH
   └── on_error → PreparationError

5. EXECUTION stage
   ├── on_start → PATCH
   ├── BackendRegistry.get(provider_tag) → BackendAdapter
   ├── adapter.submit(circuit, shots) → JobHandle
   ├── sync providers (Quao, IBM Quantum): wait for result
   ├── async providers (IBM Cloud, RIKEN):
   │     PollStrategy.poll(handle, on_heartbeat) with exponential backoff
   ├── on_done  → PATCH
   └── on_error → TranspilationError | ExecutionError | QuotaError

6. ANALYSIS stage
   ├── on_start → PATCH
   ├── extract existing: histogram, execution_time, shots,
   │                     provider_job_id, job_status
   ├── extract new:      calibration_snapshot, transpiler_version,
   │                     qubit_layout, circuit_depth_before,
   │                     circuit_depth_after, swap_count
   ├── on_done  → PATCH
   └── on_error → AnalysisError

7. FINALIZATION stage
   ├── on_start → PATCH
   ├── post_processing_fn(result: QuappResult) → dict
   │     result carries all ANALYSIS fields including new ones
   ├── on_done  → PATCH
   └── on_error → PostProcessingError

8. PROMISE stage (async, fire-and-forget)
   ├── PostProcessingTask: PATCH callback_url with final result
   └── JobManager: job → DONE (terminal, immutable)

9. JobResponse returned
   existing: status, result, histogram, provider_job_id,
             execution_time, shots, qubit_amount
   new:      calibration_snapshot, transpiler_version, qubit_layout,
             circuit_depth_before, circuit_depth_after, swap_count
```

---

## 6. Implementation Priority

| # | Change | Effort | Risk | Dependency |
|---|--------|--------|------|------------|
| 1 | `HandlerContext` + typed contract | Low | Low — additive, shim for legacy | none |
| 2 | Extended ANALYSIS + `JobResponse` fields | Medium | Low — additive fields | none |
| 3 | Error taxonomy (6 typed classes) | Medium | Low — additive, replaces generic Error | none |
| 4 | `BackendAdapter` interface + `BackendRegistry` | Medium | Medium — refactors factory internals | Change 1 |
| 5 | `PollStrategy` interface (IBM Cloud, RIKEN) | Medium | Medium — changes device implementations | Change 4 |

Changes 1–3 are independent and can ship in any order.
Changes 4–5 depend on Change 1 being in place first.

**Recommended first sprint:** Changes 1 + 2. Unblocks researchers immediately (reproducibility metadata), fixes the contract for all three personas, zero pipeline risk.

---

## 7. What Does Not Change

- The 5-stage pipeline structure (PREPARATION → EXECUTION → ANALYSIS → FINALIZATION → PROMISE)
- The `on_start` / `on_done` / `on_error` HTTP callback mechanism
- `JobManager` (multiprocessing.Manager, pub-sub, terminal state immutability)
- `AsyncInvocationTask`, `CircuitExportTask`, `PostProcessingTask`
- `JobFetchingHandler` (IBM Quantum job polling — separate path, unaffected)
- The `InvocationRequest` event format received from the platform
- The public entry point signature: `QiskitHandlerFactory.create_handler(event, prep_fn, post_fn)`

---

## 8. Open Questions

1. **Legacy handler migration timeline** — how long to support the zero-arg `circuit_preparation_fn()` shim before deprecating?
2. **OQC calibration data** — OQC's API may not expose T1/T2 per-qubit; confirm what is available and whether `None` fields in `JobResponse` are acceptable to the platform.
3. **`max_poll_duration` default** — 3600s is conservative; confirm acceptable range with platform team.
4. **Entry-point vs explicit registration** — decide whether third-party adapter registration should use Python `importlib.metadata` entry-points (zero-config, requires packaging) or explicit `BackendRegistry.register()` calls (simpler, requires code change).

---

*Design based on: architecture research (50-query study), official pipeline analysis (`current_state.md`), and user persona study (`report_current.md`)*
