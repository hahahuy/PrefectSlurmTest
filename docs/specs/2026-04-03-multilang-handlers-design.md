# Multi-Language Handler Support — Architecture Design
_Date: 2026-04-03_

## Context

The current pipeline executes user-supplied Python handlers (`.py`) through
`importlib` with a two-function contract:

```
circuit_preparation_fn(ctx) → QuantumCircuit   # Stage 1: prepare
post_processing_fn(result)  → dict              # Stage 4: finalize
```

Stages 2 (Aer simulation) and 3 (metric extraction) are orchestrated by the
pipeline and not user-facing. The goal is to let users write handlers in
**C++** (`handler.cpp`) and **Rust** (`handler.rs`) in addition to Python,
with performance as the primary driver.

---

## Goals

1. **Multi-language handlers** — users drop a `handler.py`, `handler.cpp`, or
   `handler.rs` file; the pipeline dispatches correctly without config changes.
2. **Higher throughput** — remove the Python GIL as the scheduling bottleneck
   for many concurrent jobs.
3. **Heavier per-job compute** — C++/Rust handlers run native code for
   optimization loops (VQE, QAOA parameter sweeps) without Python overhead.
4. **Python backward compatibility** — all existing `.py` handlers continue to
   work unchanged.

---

## Handler Protocol (language-agnostic)

All handlers, regardless of language, communicate through the **job directory
file artifacts**. The pipeline is the source of truth for file layout.

### File layout per job

```
jobs/{job_id}/
  context.json       ← written by pipeline before calling prepare
  circuit.qasm       ← written by handler prepare stage
  circuit.json       ← written by pipeline (qpy_b64 + metadata)
  result.json        ← written by pipeline after Aer execution
  analysis.json      ← written by pipeline after metric extraction
  output.json        ← written by handler finalize stage
  steps.log          ← append-only log, written by pipeline
```

### context.json (pipeline → handler)

```json
{
  "job_id": 42,
  "handler_path": "src/test/handler.cpp",
  "device": "aer_simulator_statevector",
  "shots": 1024,
  "payload": { "bond_length": 0.735, "optimizer": "COBYLA" }
}
```

### Handler invocation protocol

For subprocess-based handlers (B.1 and B.2), the pipeline invokes the handler
binary with a single argument: the job directory path.

```
./handler_binary  jobs/42
```

The binary reads what it needs from `context.json`, and writes its outputs:
- **Prepare stage** → writes `circuit.qasm` (OpenQASM 3)
- **Finalize stage** → reads `analysis.json`, writes `output.json`

The pipeline distinguishes stages by which files exist:
- `circuit.qasm` absent → run as **prepare**
- `circuit.qasm` present, `output.json` absent → run as **finalize**

### Important constraint: no cross-stage state for C++/Rust

Python handlers can store module-level variables that persist from prepare to
finalize (the "Option C" VQE pattern). C++/Rust subprocess handlers **cannot**
share in-process state between stages. Any state that must survive from prepare
to finalize must be serialised to a file in the job directory (e.g.
`ctx_state.json`). This is by design — it makes the contract explicit and
debuggable.

---

## Approach B.1 — Rust Worker replacing Mock Slurm only

**Scope:** Replace `src/mock_slurm/` with a Rust service. Prefect orchestration
layer (`src/prefect_flow/`) is unchanged and continues calling the same REST API.

### Architecture

```
┌──────────────────────────────────┐
│  Prefect Flow  (unchanged)       │
│  submit → poll → collect         │
└────────────┬─────────────────────┘
             │  HTTP (same REST API)
             ▼
┌──────────────────────────────────────────────┐
│  Rust Worker  (replaces mock_slurm/)         │
│                                              │
│  axum HTTP server                            │
│    POST /jobs      → job queue (tokio chan)  │
│    GET  /jobs/{id} → in-memory state         │
│    GET  /jobs/{id}/output                    │
│    DELETE /jobs/{id}                         │
│    GET  /logs/{id} → SSE stream              │
│                                              │
│  Job executor  (tokio::spawn per job)        │
│    detect_handler_type(path)                 │
│      .py  → PythonRunner                     │
│      .cpp → CppRunner (compile + exec)       │
│      .rs  → RustRunner (cargo build + exec)  │
│                                              │
│  Stages: prepare → [Aer via subprocess] →   │
│          analyse → finalize                  │
└──────────────────────────────────────────────┘
             │
             │  Aer simulation (Stage 2, unchanged)
             ▼
      Python subprocess: python -m quapp_aer_runner jobs/{id}
```

### Handler runners

| Runner | Prepare | Finalize |
|--------|---------|----------|
| `PythonRunner` | `python -c "import handler; ..."` or thin wrapper script | same |
| `CppRunner` | `g++ handler.cpp -o handler_bin -lquapp_sdk && ./handler_bin jobs/{id}` | same binary, second invocation |
| `RustRunner` | `cargo build --manifest-path handler/Cargo.toml && ./target/release/handler jobs/{id}` | same binary, second invocation |

**Compilation is cached** by hash of handler source file — recompile only on
change.

### Python handler bridge

Python handlers cannot be invoked as binaries directly. The Rust worker spawns:

```
python quapp_bridge.py <handler_path> jobs/<job_id>
```

`quapp_bridge.py` is a thin shim that reads `context.json`, calls
`circuit_preparation_fn()` or `post_processing_fn()`, and writes the output
file. The existing `importlib` loading logic moves here verbatim. Module-level
state still works because both stages are invoked in the **same Python process**
(the bridge keeps the module in memory and re-enters for finalize).

### Concurrency model

```
tokio runtime
  ├── axum HTTP server task
  └── per-job task (tokio::spawn)
        ├── Stage 1: spawn Python/C++/Rust subprocess (await)
        ├── Stage 2: spawn Aer Python subprocess (await)
        ├── Stage 3: spawn analysis subprocess (await)
        └── Stage 4: spawn finalize subprocess (await)
```

No GIL in the scheduler loop. Hundreds of jobs can be in-flight concurrently;
each awaits its subprocess without blocking others.

### Data flow

```
Submission:
  POST /jobs → JobRecord{state: PENDING} stored in DashMap<u32, JobRecord>
             → job_id returned immediately
             → tokio::spawn(execute_job(record))

Execution (per job):
  prepare:   write context.json → spawn handler → wait → read circuit.qasm
  execute:   spawn quapp_aer_runner → wait → read result.json
  analyse:   spawn quapp_analysis → wait → read analysis.json
  finalize:  spawn handler (second time) → wait → read output.json
  → update JobRecord{state: COMPLETED}

Polling:
  GET /jobs/{id} → read JobRecord from DashMap → return JSON
```

### REST API surface (identical to current mock_slurm)

| Method | Path | Notes |
|--------|------|-------|
| GET | `/health` | liveness |
| POST | `/jobs` | submit, returns `{job_id}` |
| GET | `/jobs` | list all |
| GET | `/jobs/{id}` | status + steps |
| GET | `/jobs/{id}/output` | final output.json |
| DELETE | `/jobs/{id}` | cancel |
| GET | `/logs/{id}` | SSE log stream |

No API changes → Prefect layer requires zero modification.

### Key dependencies (Rust)

| Crate | Purpose |
|-------|---------|
| `axum` | HTTP server |
| `tokio` | async runtime |
| `serde` / `serde_json` | JSON serialisation |
| `dashmap` | concurrent job state store |
| `tokio::process::Command` | async subprocess |
| `uuid` | job IDs (or atomic u32 counter) |
| `tracing` / `tracing-subscriber` | structured logging |

### Compile cache

Handler source is hashed (SHA-256). Compiled binaries stored in
`jobs/.cache/{handler_hash}/handler_bin`. On submission:
1. Hash handler source
2. If cache hit → skip compilation
3. If cache miss → compile, store in cache

---

## Approach B.2 — Full Rust Stack (Rust replaces Slurm + Prefect)

**Scope:** B.1 plus replacing `src/prefect_flow/` with a Rust job broker that
absorbs submit/poll/collect and exposes its own submission API.

### What Prefect provides today (from code audit)

| Prefect feature used | Code location | Replacement |
|---|---|---|
| `@flow` wrapper | `flow.py:16` | plain `async fn` in Rust |
| `@task(retries=3)` on submit | `tasks.py:34` | `tokio-retry` |
| `@task(retries=5)` on poll | `tasks.py:49` | retry loop in `execute_job` |
| Exponential backoff in poll | `tasks.py:73` | `tokio::time::sleep` |
| `.serve(name="default")` deployment | `flow.py:54` | broker's own HTTP endpoint |
| `PREFECT_API_URL` worker pickup | env var | broker polls its own queue |

### Additional components in B.2

```
┌─────────────────────────────────────────────────┐
│  Rust Broker  (new — absorbs prefect_flow/)     │
│                                                  │
│  POST /submit   → validates handler + payload   │
│                 → enqueues to job queue          │
│  GET  /status/{run_id}                          │
│  GET  /result/{run_id}                          │
│                                                  │
│  Internal: calls Rust Worker REST API            │
│    (submit_job, poll_status, collect_result)     │
│    with retry logic (tokio-retry)                │
└──────────────┬──────────────────────────────────┘
               │
               ▼
       Rust Worker (B.1, unchanged)
```

The dashboard submits to the Broker instead of directly to the Worker. The
Broker owns retry logic, timeout enforcement, and run-level state. The Worker
owns job-level execution. The split maps to Prefect's flow/task boundary.

### What is dropped

- `prefect` Python package dependency
- `PREFECT_API_URL` / Prefect Server / Prefect Worker processes
- Prefect UI (flow run history) — replaced by existing dashboard

---

## Path to Approach C — Rust Core with Native Plugin Model

> **Future concern — not in scope for B.1 or B.2 implementation.**
> Documented here as the architectural north star.

### What changes

Instead of spawning handler subprocesses per stage, the Rust worker **loads
handler shared libraries** (`.so` / `.dll`) directly into its process space.
Call overhead drops from ~1ms (subprocess spawn) to ~50ns (function pointer
call). Relevant at 500+ concurrent jobs per node.

### Handler ABI

The stable interface that all language handlers must expose:

```c
// quapp_handler_sdk.h  — required by C++ handlers
// Also used as the extern "C" boundary for Rust handlers

#include <stddef.h>
#include <stdint.h>

typedef struct QuappContext {
    uint32_t    job_id;
    const char* payload_json;   // UTF-8, null-terminated
    const char* device;
    uint32_t    shots;
    const char* job_dir;        // absolute path
} QuappContext;

typedef struct QuappResult {
    const char* qasm;           // prepare stage: OpenQASM 3 string (heap-alloc)
    const char* output_json;    // finalize stage: JSON string (heap-alloc)
    const char* error;          // NULL on success
} QuappResult;

// Required exports from every handler .so
QuappResult* quapp_prepare (const QuappContext* ctx);
QuappResult* quapp_finalize(const QuappContext* ctx, const char* analysis_json);
void         quapp_free    (QuappResult* result);   // handler owns allocation
```

```rust
// Rust handlers: implement via extern "C"
#[no_mangle]
pub extern "C" fn quapp_prepare(ctx: *const QuappContext) -> *mut QuappResult { ... }

#[no_mangle]
pub extern "C" fn quapp_finalize(ctx: *const QuappContext, analysis: *const c_char)
    -> *mut QuappResult { ... }

#[no_mangle]
pub extern "C" fn quapp_free(result: *mut QuappResult) { ... }
```

### ABI stability problems and mitigations

| Problem | Cause | Mitigation |
|---|---|---|
| **C++ name mangling** | C++ compilers mangle function names; different compilers produce incompatible symbols | Require `extern "C"` wrapper around all exported symbols |
| **`libstdc++` version mismatch** | Handler compiled with GCC 13, worker compiled with GCC 12 — `std::string` ABI differs | Pass only C primitives (`char*`, `uint32_t`) across the boundary; no STL types |
| **Rust ABI instability** | Rust has no stable ABI between compiler versions; `repr(Rust)` structs change layout | Use `#[repr(C)]` on all structs crossing the boundary; `extern "C"` on all exports |
| **Memory ownership ambiguity** | Who frees the `QuappResult*`? | `quapp_free()` is mandatory — handler allocates and frees its own memory |
| **Panic unwinding across FFI** | Rust panic through C boundary is undefined behaviour | `catch_unwind` at the FFI boundary in the Rust worker before calling handler symbols |
| **Symbol collision** | Two handlers both export `quapp_prepare` — dynamic linker picks one | Load each handler with `dlopen(RTLD_LOCAL)` not `RTLD_GLOBAL`; never `RTLD_GLOBAL` |

### WASM alternative (eliminates ABI entirely)

Compile handlers to WASM (`wasm32-wasi` target). Run inside `wasmtime` embedded
in the Rust worker. ABI is the WASI standard interface — stable, sandboxed,
no `libstdc++` dependency. ~10-15% performance penalty vs native `.so`. Best
choice for untrusted third-party handlers or heterogeneous cluster nodes.

### Migration path from B.1 → C

1. **B.1** ships the subprocess model (`.py` bridge, `.cpp`/`.rs` binaries)
2. **B.1.1** adds compile cache + handler SDK headers/crates
3. **C** adds `dlopen`-based loader alongside the subprocess runner
4. Handler authors opt in to `.so` via a `#[quapp::plugin]` proc-macro (Rust)
   or `QUAPP_PLUGIN=1` build flag (C++); subprocess path remains as fallback
5. WASM loader added as a third backend for sandboxed/untrusted handlers

The subprocess and `.so` paths are **not mutually exclusive** — both can coexist
in the same Rust worker, selected by a field in `context.json`:
`"execution_mode": "subprocess" | "plugin" | "wasm"`.

---

## Branch Strategy

| Branch | Scope | Status |
|--------|-------|--------|
| `rust/planA-1` | Implement B.1 — Rust worker replacing mock_slurm | **build** |
| `rust/planA-2` | Plan for B.2 — full Rust stack + path to C | **plan doc only** |

---

## Out of Scope

- Real Slurm integration (SBATCH, squeue)
- Authentication / multi-tenant job isolation
- Distributed nodes (single-node assumed)
- WASM handler support (documented as future path only)
- Dashboard UI changes
