# Proposal: Refactoring the Quapp Handler Processor Architecture

**To:** Team Lead
**From:** Engineering
**Date:** 2026-04-01
**Re:** Why we should refactor the official quapp handler processing pipeline and how to make it work better for each user type

---

## 1. How the Official System Works Today

The quapp handler processor is a two-library system (`qapp-common` + `quapp-qiskit`) with a single public entry point:

```python
QiskitHandlerFactory.create_handler(event, circuit_preparation_fn, post_processing_fn)
```

Handler authors provide two functions:
- `circuit_preparation_fn()` → `QuantumCircuit` — builds the circuit (no arguments; payload accessed via implicit request context)
- `post_processing_fn(result)` → `dict` — processes the raw vendor result object

Internally, the system routes each job through a 5-stage pipeline, with HTTP callbacks to the platform backend at each stage boundary:

```
PREPARATION  →  EXECUTION  →  ANALYSIS  →  FINALIZATION  →  PROMISE
```

It supports 5 providers (Quao/Aer, IBM Quantum, IBM Cloud, OQC, RIKEN), runs the full invocation in a 20-thread async pool, and returns a structured `JobResponse` containing histogram, execution time, shots, qubit count, and vendor job ID.

---

## 2. Who Is Actually Using This

Based on the user research, there are three distinct groups interacting with the quapp handler processor, each with fundamentally different goals:

### Persona A: Quantum Researchers
*(VQE, QAOA, quantum chemistry, quantum ML — submitting to IBM Quantum, OQC, or RIKEN)*

They write `circuit_preparation_fn` to encode a scientific problem and `post_processing_fn` to extract meaningful results (expectation values, energy estimates, probability distributions). They run on real hardware. They need to publish reproducible results.

### Persona B: Students / Algorithm Learners
*(Learning Grover's, Shor's, Bell states, entanglement — using Quao/Aer simulator)*

They write handlers as coursework or self-study, running against the Quao quantum simulator. They need fast feedback and clear output. The ANALYSIS stage histogram is the primary thing they care about.

### Persona C: Developers / App Builders
*(Extending quapp — new handlers, new providers, integrating quantum jobs into classical pipelines)*

They work at the framework level: adding provider support, wiring up handler factories, building integrations. They need a stable, extensible, well-typed contract.

---

## 3. Where the Official Architecture Falls Short

### 3.1 The handler contract is implicit and fragile

`circuit_preparation_fn()` receives no arguments. The payload (`input`, `shots`, `device_name`, etc.) is accessed via an implicit request context that is not documented, not type-hinted, and not enforced.

**Impact on all three personas:**
- Researchers and students writing their first handler have no IDE support, no autocomplete, and no obvious way to discover available fields
- Developers extending the system have no typed interface to code against
- Any refactor of the context object is a silent breaking change with no compiler warning

**What it should be:**
```python
def circuit_preparation_fn(ctx: HandlerContext) -> QuantumCircuit:
    payload = ctx.input
    shots   = ctx.shots
    device  = ctx.device_name
```
An explicit, typed `HandlerContext` object passed as an argument — same data, made visible.

---

### 3.2 ANALYSIS stage produces too little for researchers

The ANALYSIS stage currently extracts: histogram counts, provider job ID, job status string, execution time in ms, and shot count. These are returned in `JobResponse`.

What is **not** captured:
- Calibration snapshot (T1/T2/gate fidelity at the moment of execution)
- Transpiler version used
- Physical qubit layout (which physical qubits were mapped to which logical qubits)
- Circuit depth before and after transpilation
- Gate count inflation from SWAP insertion

**Impact on Persona A (Researchers):**
If IBM Quantum's backend recalibrates between two runs of the same experiment, the researcher has no record of which calibration state produced which result. This makes the results non-reproducible and unpublishable. The transpilation metrics gap means a researcher cannot distinguish between a poor algorithmic result and a poor transpilation result — both look identical in the current output.

**What it should produce additionally:**
```python
# Extend JobResponse — additive, not breaking
calibration_snapshot: dict   # T1/T2/gate fidelity at execution time
transpiler_version:   str    # e.g. "qiskit-terra==0.25.0"
qubit_layout:         list   # physical qubit mapping used
circuit_depth_before: int    # user's original circuit depth
circuit_depth_after:  int    # post-transpilation depth
swap_count:           int    # SWAP gates inserted by router
```

All of this data is available from the Qiskit runtime at execution time. This is a collection and forwarding change, not new computation.

---

### 3.3 Provider extension requires modifying library internals

Adding a new backend (e.g., IonQ, Quantinuum) requires editing `QiskitProviderFactory` and `QiskitDeviceFactory` directly — both are switch-on-tag factory classes inside the library. There is no plugin or registration mechanism.

**Impact on Persona C (Developers):**
Any team or external contributor wanting to add a provider must fork the library or submit a PR that touches core factory logic. This couples provider diversity to library release cycles.

**What it should be:**
A `BackendAdapter` registration interface:
```python
class BackendAdapter:
    def submit(self, circuit, shots) -> JobHandle: ...
    def poll(self, handle) -> JobStatus: ...
    def fetch_result(self, handle) -> RawResult: ...
    def get_calibration(self) -> CalibrationData: ...

# Registration (entry-point or config-based)
QiskitHandlerFactory.register_backend("IONQ", IonQAdapter)
```
New providers become plugins that self-register — no changes to factory internals required.

---

### 3.4 Async providers use hardcoded polling with no backpressure

IBM Cloud and RIKEN use a hardcoded 5-second polling loop inside the device implementation. There is no adaptive backoff, no maximum retry count surfaced to the caller, and no way for the platform to know the job is still being polled vs. has silently hung.

**Impact on Persona A (Researchers):** Long-running RIKEN or IBM Cloud jobs have no health signal during execution. If the polling loop hangs, the job appears frozen from the platform's perspective with no `on_error` callback ever firing.

**What it should do:**
- Exponential backoff with configurable max wait
- Emit a periodic heartbeat callback to the platform (not just `on_start`/`on_done`)
- Surface a `max_poll_duration` option in `InvocationRequest` so callers can set deadlines

---

### 3.5 Error reporting is one-size-fits-all

When a job fails, the system fires `on_error` to the platform with a generic `Error` object. There is no structured classification of failure type. A transpilation failure, a hardware timeout, a quota exhaustion, and a `post_processing_fn` exception all look the same to the platform and to the handler author.

**Impact on all three personas:**
- Researchers cannot programmatically distinguish a hardware decoherence failure (retry on different backend) from a circuit validity error (fix the circuit)
- Students see an opaque failure with no actionable guidance
- Developers cannot write recovery logic in `post_processing_fn` without catching generic exceptions

**What it should be — a typed failure taxonomy:**

| Category | Trigger | Suggested Action |
|---|---|---|
| `PreparationError` | Exception in `circuit_preparation_fn` | Fix circuit logic |
| `TranspilationError` | Circuit incompatible with device topology | Reduce qubit count or change device |
| `ExecutionError` | Hardware timeout or device fault | Retry on alternate backend |
| `AnalysisError` | Result parsing or metadata extraction fails | Platform bug — report |
| `PostProcessingError` | Exception in `post_processing_fn` | Fix post-processing logic |
| `QuotaError` | Shot budget or rate limit exceeded | Check account limits |

---

## 4. Proposed Changes, Ordered by Priority

| # | Change | Personas Affected | Effort | Risk |
|---|--------|------------------|--------|------|
| 1 | Typed `HandlerContext` passed to `circuit_preparation_fn` | All three | Low | Low — additive; old zero-arg signature can be deprecated gracefully |
| 2 | Emit calibration snapshot + transpilation metrics in ANALYSIS | Researchers | Medium | Low — extend `JobResponse`, data already available at runtime |
| 3 | Structured error taxonomy with typed exception classes | All three | Medium | Low — additive; existing `on_error` path unchanged |
| 4 | `BackendAdapter` plugin interface for provider registration | Developers | Medium | Medium — refactors factory internals, needs versioned rollout |
| 5 | Adaptive polling with heartbeat callback for async providers | Researchers | Medium | Medium — changes IBM Cloud + RIKEN device implementations |

Changes 1–3 are independent and can ship in any order. Changes 4–5 depend on having the typed context (Change 1) in place first.

---

## 5. What We Are Not Proposing

- We are not proposing replacing `JobManager` or the multiprocessing-based pub-sub system
- We are not proposing moving to an event bus (Kafka/Pulsar) — that belongs in a longer-horizon platform redesign
- We are not proposing changing the 5-stage pipeline structure — PREPARATION → EXECUTION → ANALYSIS → FINALIZATION → PROMISE is sound and should remain

The current system is correct in production. What we are fixing is its **extensibility surface** (provider plugins), its **observability gap** (reproducibility metadata), and its **developer contract** (implicit context → explicit typed argument).

---

*Grounded in: `current_state.md` (official pipeline analysis), `report_current.md` (quantum broker architecture research + user persona study)*
