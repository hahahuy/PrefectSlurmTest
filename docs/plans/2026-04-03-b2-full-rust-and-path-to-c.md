# Full Rust Stack + Path to Approach C — Plan

> **Status:** Design plan only. Not for immediate implementation.
> Build and ship `rust/planA-1` (B.1) first. Return here when B.1 is stable.

**Goal:** Replace both `src/mock_slurm/` AND `src/prefect_flow/` with a Rust
stack. Then document the evolution path to Approach C (native `.so` plugin
model).

**Prerequisite:** `rust/planA-1` merged and validated.

---

## Part 1 — B.2: Full Rust Stack (replace Prefect too)

### What Prefect is doing today (from code audit)

| Feature | File | Lines | Replacement cost |
|---------|------|-------|-----------------|
| `@flow` wrapper — named, trackable execution unit | `flow.py:16` | trivial | plain `async fn` |
| `@task(retries=3)` on submit | `tasks.py:34` | low | `tokio-retry` |
| `@task(retries=5)` + exponential backoff on poll | `tasks.py:49–74` | low | retry loop |
| HTTP client (`httpx`) → SlurmClient | `slurm_client.py` | low | `reqwest` |
| `.serve(name="default")` deployment pickup | `flow.py:54` | **medium** | Rust broker HTTP server |
| Flow run history / Prefect UI | external | — | keep existing dashboard |

The only non-trivial part is `.serve()` — Prefect's worker polls its server for
new flow runs. The replacement is a **Rust Broker** that accepts submission
requests and internally drives the same submit→poll→collect cycle.

### New component: Rust Broker

```
┌─────────────────────────────────────────────────┐
│  Dashboard  (unchanged)                          │
│  POST /submit  GET /status  GET /result          │
└───────────────┬─────────────────────────────────┘
                │  HTTP (new broker API)
                ▼
┌─────────────────────────────────────────────────┐
│  Rust Broker  (new — replaces prefect_flow/)    │
│                                                  │
│  POST /submit   →  validate + enqueue            │
│  GET  /runs/{id}/status                         │
│  GET  /runs/{id}/result                         │
│                                                  │
│  Internal loop per run:                          │
│    submit_to_worker() → retry 3×                │
│    poll_worker()      → retry 5×, backoff       │
│    collect_result()                              │
│    → update RunRecord{state, output}             │
└───────────────┬─────────────────────────────────┘
                │  HTTP (same REST API as B.1)
                ▼
      Rust Worker  (from rust/planA-1)
```

### File structure for B.2 additions

```
rust/broker/
├── Cargo.toml
└── src/
    ├── main.rs          ← entry point, axum router
    ├── config.rs        ← WorkerUrl, port, retry params
    ├── store.rs         ← RunStore: DashMap<RunId, RunRecord>
    ├── api/
    │   ├── mod.rs
    │   ├── models.rs    ← SubmitRequest, RunRecord, RunState
    │   └── routes.rs    ← submit, status, result handlers
    └── orchestrator.rs  ← async fn orchestrate_run() — submit/poll/collect loop
```

### RunRecord vs JobRecord

The Broker owns **runs** (Prefect's "flow runs"). Each run maps to exactly
one **job** in the Worker. The distinction matters at scale: a run can retry
a failed job, or fan out to multiple jobs (future: batch runs).

```rust
// broker/src/api/models.rs
pub struct RunRecord {
    pub run_id: Uuid,
    pub job_id: Option<u32>,        // set after submit_to_worker succeeds
    pub state: RunState,
    pub handler_path: String,
    pub payload: serde_json::Value,
    pub device: String,
    pub shots: u32,
    pub submitted_at: DateTime<Utc>,
    pub finished_at: Option<DateTime<Utc>>,
    pub output: Option<serde_json::Value>,
    pub error: Option<String>,
}

pub enum RunState { Queued, Submitted, Running, Completed, Failed }
```

### orchestrator.rs sketch

```rust
pub async fn orchestrate_run(record: SharedRun, worker_url: String) {
    // 1. Submit to worker — retry 3× with 2s delay
    let job_id = retry(3, Duration::from_secs(2), || {
        http_post(&format!("{worker_url}/jobs"), run_to_job_payload(&record))
    }).await?;

    update_run(&record, |r| { r.job_id = Some(job_id); r.state = RunState::Submitted; });

    // 2. Poll until terminal — retry 5×, exponential backoff capped at 60s
    let mut backoff = Duration::from_secs(2);
    let deadline = Instant::now() + Duration::from_secs(300);
    loop {
        tokio::time::sleep(backoff).await;
        backoff = (backoff * 2).min(Duration::from_secs(60));
        if Instant::now() > deadline {
            update_run(&record, |r| { r.state = RunState::Failed;
                r.error = Some("timeout".into()); });
            return;
        }
        let status = http_get(&format!("{worker_url}/jobs/{job_id}")).await?;
        match status["state"].as_str() {
            Some("COMPLETED") => break,
            Some("FAILED") => {
                update_run(&record, |r| { r.state = RunState::Failed;
                    r.error = status["error"].as_str().map(String::from); });
                return;
            }
            _ => continue,
        }
    }

    // 3. Collect result
    let output = http_get(&format!("{worker_url}/jobs/{job_id}/output")).await?;
    update_run(&record, |r| {
        r.state = RunState::Completed;
        r.output = Some(output);
        r.finished_at = Some(Utc::now());
    });
}
```

### What gets deleted

| Component | Deleted in B.2 |
|---|---|
| `src/prefect_flow/flow.py` | ✅ |
| `src/prefect_flow/tasks.py` | ✅ |
| `src/prefect_flow/slurm_client.py` | ✅ |
| `src/prefect_flow/__init__.py` | ✅ |
| `prefect` from `requirements.txt` | ✅ |
| `PREFECT_API_URL` env var | ✅ |
| `mock_prefect` service in docker-compose | ✅ |

### What stays the same

- The dashboard submits to a different URL (`http://broker:8002/submit` instead
  of the Prefect API), but the payload schema is identical.
- All 10 Python handlers, `quapp_utils.py`, `quapp_bridge.py` — unchanged.
- The Rust Worker from B.1 — unchanged.

### Implementation tasks for B.2 (when ready)

1. Scaffold `rust/broker/` (same pattern as Task 1 of B.1)
2. `RunStore` + `RunRecord` models (same pattern as Task 2 of B.1)
3. Submit + status + result API (same pattern as Task 3 of B.1)
4. `orchestrate_run()` with retry logic
5. Wire spawn into submit route
6. Update docker-compose: add `broker` service, remove `prefect_worker` service
7. Update dashboard: change submit URL from Prefect API to broker
8. Delete `src/prefect_flow/`

Estimated effort: **2–3 weeks** (simpler than B.1 since patterns are established).

---

## Part 2 — Path to Approach C: Native Plugin Model

> **Future concern.** Not planned for implementation until B.2 is running in
> production and per-node job throughput is measured as the bottleneck.

### When to consider C

Move to C when **all** of these are true:
- B.2 is in production on a real Slurm cluster
- Profiling shows subprocess spawn cost is measurable (>5% of total job time)
- Node concurrency exceeds 200 simultaneous jobs per node
- Handler authors are willing to adopt the SDK and build toolchain

If subprocess overhead is not measurable, stay on B.2. Premature optimisation.

### What changes from B.2

Only the **Rust Worker** changes. The Broker, dashboard, and handler protocol
files (`context.json`, `circuit.qasm`, etc.) are unchanged.

```
B.2 Worker:          B.2 + C Worker:
───────────          ───────────────────────────────
spawn subprocess  →  dlopen("handler.so")
wait for exit     →  call function pointer (~50ns)
read output file  →  receive return value directly
```

### Handler ABI (C interface, required for all languages)

```c
/* quapp_handler_sdk.h — distributed with the worker */
#include <stdint.h>

typedef struct {
    uint32_t    job_id;
    const char* payload_json;   /* UTF-8, null-terminated */
    const char* device;
    uint32_t    shots;
    const char* job_dir;        /* absolute path */
} QuappCtx;

typedef struct {
    const char* qasm;           /* prepare: OpenQASM 3 string; finalize: NULL */
    const char* output_json;    /* finalize: JSON string; prepare: NULL */
    const char* error;          /* NULL on success */
} QuappResult;

/* Every handler .so must export these three symbols */
QuappResult* quapp_prepare (const QuappCtx* ctx);
QuappResult* quapp_finalize(const QuappCtx* ctx, const char* analysis_json);
void         quapp_free    (QuappResult* r);   /* handler owns the allocation */
```

C++ handlers wrap internals however they want; the only rule is `extern "C"` on
the three exported functions and `#[repr(C)]` on any structs that cross the boundary.

Rust handlers:
```rust
#[repr(C)] pub struct QuappCtx  { /* mirror of C struct */ }
#[repr(C)] pub struct QuappResult { /* mirror of C struct */ }

#[no_mangle]
pub extern "C" fn quapp_prepare(ctx: *const QuappCtx) -> *mut QuappResult {
    std::panic::catch_unwind(|| { /* implementation */ })
        .unwrap_or_else(|_| /* return error QuappResult */)
}
// quapp_finalize, quapp_free — same pattern
```

### ABI stability problems and mitigations

| Problem | Root cause | Mitigation |
|---|---|---|
| **C++ name mangling** | `g++ -o` mangles non-`extern "C"` symbols | Require `extern "C"` on all 3 exports; C++ internals untouched |
| **`libstdc++` version mismatch** | Handler built with GCC 13, worker with GCC 12; `std::string` ABI differs | Pass only C primitives across boundary; no STL in ABI |
| **Rust ABI instability** | `repr(Rust)` struct layout changes between rustc versions | `#[repr(C)]` on all cross-boundary structs; `extern "C"` on all exports |
| **Memory ownership** | Both sides might free the same pointer | `quapp_free()` mandatory; worker never frees `QuappResult*` directly |
| **Panic across FFI** | Rust panic unwinds through C frame → UB | `std::panic::catch_unwind` inside every `extern "C"` fn |
| **Symbol collision** | Two `.so` files both export `quapp_prepare` | `dlopen(path, RTLD_LOCAL)` — never `RTLD_GLOBAL` |
| **soname / version drift** | Worker v1.2 loads handler compiled for v1.0 ABI | Embed `QUAPP_ABI_VERSION = 1` constant; worker checks before calling |

### WASM alternative

Compile handlers to `wasm32-wasi`. Run inside `wasmtime` (embedded in the
Rust worker via the `wasmtime` crate). Eliminates every ABI problem above.
~10–15% overhead vs native `.so`. Best choice for:
- Untrusted third-party handlers
- Heterogeneous cluster nodes (different OS/arch)
- CI/CD where you can't guarantee compiler version parity

WASM does not require distributing the SDK header — the WASI interface is the ABI.

### Plugin loader design in the Worker

```rust
// Coexists with the subprocess runner from B.1.
// Selected by "execution_mode" field in context.json.

pub enum HandlerBackend {
    Subprocess,          // B.1 default
    NativePlugin,        // Approach C opt-in
    Wasm,               // future
}

pub struct PluginLoader {
    lib: libloading::Library,
    prepare_fn:  unsafe extern "C" fn(*const QuappCtx) -> *mut QuappResult,
    finalize_fn: unsafe extern "C" fn(*const QuappCtx, *const c_char) -> *mut QuappResult,
    free_fn:     unsafe extern "C" fn(*mut QuappResult),
}

impl PluginLoader {
    pub fn load(so_path: &Path) -> Result<Self> {
        unsafe {
            let lib = libloading::Library::new(so_path)?;
            // Verify ABI version before loading symbols
            let abi_ver: libloading::Symbol<*const u32> = lib.get(b"QUAPP_ABI_VERSION\0")?;
            assert_eq!(**abi_ver, 1, "ABI version mismatch");
            let prepare_fn  = lib.get(b"quapp_prepare\0")?;
            let finalize_fn = lib.get(b"quapp_finalize\0")?;
            let free_fn     = lib.get(b"quapp_free\0")?;
            Ok(Self { lib, prepare_fn: *prepare_fn,
                      finalize_fn: *finalize_fn, free_fn: *free_fn })
        }
    }
}
```

Crate needed: `libloading = "0.8"`.

### Migration path from B.1 → B.2 → C

```
rust/planA-1  (build now)
  └─ Rust Worker replaces mock_slurm
  └─ Subprocess model for all handlers
  └─ Python bridge preserves module state
  └─ C++/Rust handlers via compiled binaries

rust/planA-2  (after B.1 is stable)
  └─ Rust Broker replaces prefect_flow
  └─ submit→poll→collect in Rust with tokio-retry
  └─ Prefect dependency removed

Approach C  (after B.2 in production + profiling shows need)
  └─ Add quapp_handler_sdk.h to worker repo
  └─ Add PluginLoader (libloading) alongside subprocess runner
  └─ C ABI contract: quapp_prepare / quapp_finalize / quapp_free
  └─ execution_mode field selects backend per-job
  └─ Subprocess path retained as fallback
  └─ (Optional) wasmtime backend for sandboxed handlers
```

No flag days. Each step is additive. The subprocess path is never removed —
it remains the default for Python handlers and the fallback for C++/Rust.

---

## Decision Checklist Before Starting B.2

- [ ] B.1 passes all tests (`cargo test`, `python -m pytest`)
- [ ] B.1 runs in docker-compose without errors
- [ ] At least one batch job (sample.json) completes end-to-end through Rust worker
- [ ] Dashboard correctly shows job state from Rust worker
- [ ] Decision made on broker API schema (does dashboard need changes?)

## Decision Checklist Before Starting C

- [ ] B.2 running in production (real Slurm or realistic load test)
- [ ] Profiling shows subprocess spawn is measurable overhead
- [ ] Handler SDK (`.h` + `.rs` crate) reviewed and stabilised
- [ ] ABI version strategy agreed (semantic versioning? date-based?)
- [ ] Build toolchain documented (which GCC/clang version is the cluster standard?)
