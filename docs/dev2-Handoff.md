# Dev2 Handoff — Multi-Language Ingestion Pipeline

**Branch:** `rust/planA-2`  
**Date:** 2026-04-05  
**Last commit:** `1316b67` — test(ingestion): add integration tests — qiskit/qasm3/qasm2 end-to-end

---

## What This Branch Does

This branch adds a **language-agnostic ingestion layer** that sits in front of the existing P-E-A-F pipeline.

Before this: only Python `.py` handler files worked — the executor loaded them directly.  
After this: Python (Qiskit), C++ (CUDA-Q), Rust (roqoqo), QASM2, and QASM3 files all work — they all get compiled/parsed into OpenQASM 3 first, then execution is identical.

---

## Compared with Plan A — What Changed

See [`docs/comparison-PA-vs-PA2.md`](./comparison-PA-vs-PA2.md) for a side-by-side diff.

**Summary:** The original Plan A proposal focused on improving the handler developer experience (typed `HandlerContext`, error taxonomy, backend plugins). This branch took a different direction — enabling **multi-language circuit ingestion** — which is the prerequisite for those features anyway.

| Aspect | Plan A (proposal.md) | Plan A-2 (this branch) |
|---|---|---|
| Scope | Refactor handler API | Add language ingestion layer |
| Entry point change | `HandlerContext` typed arg | `ingest_job()` pre-step |
| Executor change | HandlerContext plumbing | `ir_payload` path in Prepare |
| New subsystem | None | `src/ingestion/` (7 modules + converters) |
| Handler formats | Python only | Python, C++, Rust, QASM2, QASM3 |
| Backward compat | Breaks handler signature | Fully backward compat (handler_path still works) |

---

## The Conversion Graph — How It Works

The core mechanism is a directed graph where nodes are language names and edges are converter functions. BFS finds the shortest path from any input language to `qasm3`.

```
qiskit ──(qiskit.qasm3.dumps)──────────→ qasm3
qasm2  ──(qasm2.loads → qasm3.dumps)──→ qasm3
cuda_q ──(g++ compile + run)────────────→ qasm3
roqoqo ──(cargo build + run)───→ qasm2 ──→ qasm3
```

When you submit a Rust file, the graph automatically resolves: `roqoqo → qasm2 → qasm3` in 2 hops without you configuring anything.

**Key file:** `src/ingestion/graph.py` — `ConversionGraph` class.

To add a new language later: `graph.register_node("cirq")` + `graph.register_edge("cirq", "qiskit", cirq_to_qiskit_fn)`. Nothing else changes.

---

## End-to-End Pipeline

### High Level

```
User file (any language)
    └─ ingest_job() [Prefect task]
        └─ detect_language() → "qiskit" / "roqoqo" / etc.
        └─ graph.convert() → QASM3 string
        └─ extract_metadata() → num_qubits, depth, gate_counts
        └─ NormalizedJobSpec { qasm3_str, metadata, shots, source_language }
    └─ submit_job() → POST /jobs with ir_payload=qasm3_str
        └─ Scheduler → JobRecord(ir_payload=...)
        └─ execute_job() Prepare step
            if ir_payload:
                qc = qasm3.loads(ir_payload)      ← new path
            else:
                qc = _load_handler(handler_path)  ← legacy path (still works)
        └─ Execute / Analyse / Finalize (unchanged)
```

### Language-Specific Conversion

| Language | How converted | Subprocess? | Notes |
|---|---|---|---|
| Qiskit `.py` | Load module, call `circuit_preparation_fn()`, `qasm3.dumps(qc)` | No | In-process |
| QASM3 `.qasm` | Read file as-is | No | Pass-through |
| QASM2 `.qasm` | `qasm2.loads()` → `qasm3.dumps()` | No | Qiskit round-trip |
| CUDA-Q `.cpp` | `g++ compile` → `./binary` stdout | Yes | Binary must emit QASM3 to stdout |
| roqoqo `.rs` | `cargo build --release` → `./binary` stdout → QASM2 → QASM3 | Yes | 2-hop via graph |

**Subprocess timeouts:**
- C++ compile: 60s / run: 30s
- Rust compile: 120s (first build downloads crates) / run: 30s

---

## New Files

```
src/ingestion/
├── __init__.py
├── models.py          ← NormalizedJobSpec, CircuitMetadata, error types
├── graph.py           ← ConversionGraph with BFS path resolution
├── detectors.py       ← detect_language() — extension + import-scan
├── subprocess_runner.py ← compile_and_run_cpp / compile_and_run_rust
├── metadata.py        ← extract_metadata() — parse QASM3, get qubit/depth/gates
├── pipeline.py        ← ingest() — wires everything together
└── converters/
    ├── qiskit_to_qasm3.py
    ├── qasm2_to_qasm3.py
    ├── cuda_q_subprocess.py
    └── roqoqo_subprocess.py

handlers/              ← Example circuits in each language
├── qiskit_bell.py
├── qiskit_ghz.py
├── qiskit_grover.py
├── qiskit_qft.py
├── qasm3_teleportation.qasm
├── qasm3_phase_kickback.qasm
├── qasm2_bernstein_vazirani.qasm
├── qasm2_swap_test.qasm
├── cpp_bell.cpp
├── cpp_deutsch.cpp
├── cpp_qpe.cpp
├── rust_bell/          ← Full Cargo project (Cargo.toml + src/main.rs)
└── rust_ghz/

run_handlers.py        ← Demo script: runs all handlers through pipeline, prints summary table
```

### Modified Files

| File | What changed |
|---|---|
| `src/mock_slurm/models.py` | `JobSubmit` + `JobRecord` get `ir_payload: Optional[str]`; validator requires `handler_path` XOR `ir_payload` |
| `src/mock_slurm/scheduler.py` | Passes `ir_payload` through to `JobRecord` |
| `src/mock_slurm/executor.py` | Prepare step: if `ir_payload`, load circuit from QASM3 instead of calling handler |
| `src/prefect_flow/tasks.py` | New `ingest_job()` task; `submit_job()` forwards `ir_payload` |

---

## Tests Added

### Unit tests — `tests/ingestion/`

| File | Tests |
|---|---|
| `test_models.py` | `CircuitMetadata`, `NormalizedJobSpec`, all error types |
| `test_graph.py` | `ConversionGraph` BFS correctness, missing path raises |
| `test_detectors.py` | Extension detection, QASM version header parsing, import-scan fallback |
| `test_qiskit_to_qasm3.py` | Bell/GHZ/QFT circuits → QASM3 string |
| `test_qasm2_to_qasm3.py` | QASM2 string round-trip |
| `test_cuda_q_subprocess.py` | C++ subprocess compile+run (mocked) |
| `test_roqoqo_subprocess.py` | Rust subprocess + gate whitelist validation |
| `test_subprocess_runner.py` | Timeout, non-zero exit, empty output error cases |
| `test_metadata.py` | `extract_metadata()` — qubit count, depth, gate_counts |
| `test_pipeline.py` | `ingest()` end-to-end per language (mocked converters) |

### Unit tests — `tests/` (IR layer)

| File | Tests |
|---|---|
| `test_models_ir.py` | `JobSubmit` validator: `ir_payload` XOR `handler_path` |
| `test_executor_ir.py` | Prepare step uses `qasm3.loads()` and skips `_load_handler` |
| `test_scheduler_ir.py` | `Scheduler.submit()` stores `ir_payload` in `JobRecord` |
| `test_tasks_ir.py` | `ingest_job()` returns correct `job_def`; `submit_job()` forwards `ir_payload` |

### Integration tests

`tests/test_integration_ingestion.py` — three full-stack scenarios, no mocks, no FastAPI server:

1. **Qiskit → QASM3 → execute**: writes a `.py` handler to a temp dir, runs `ingest()`, submits via `Scheduler`, waits for `COMPLETED`
2. **QASM3 → execute**: raw `.qasm` file through full pipeline
3. **QASM2 → convert → execute**: `.qasm` with `OPENQASM 2.0` header, conversion verified

---

## Running Things

```bash
# Run all handler examples (demo)
python run_handlers.py

# Run tests
python -m pytest tests/ingestion/ -v
python -m pytest tests/test_integration_ingestion.py -v
python -m pytest tests/ -v  # everything
```

---

## Error Types to Know

All live in `src/ingestion/models.py`:

| Error | When raised |
|---|---|
| `UnsupportedFormatError` | No path in graph from detected language to qasm3 |
| `CompileError` | `g++` or `cargo build` fails |
| `SubprocessRuntimeError` | Binary exits non-zero |
| `IngestionTimeoutError` | Compile or run exceeds timeout |
| `EmptyOutputError` | Binary stdout is empty |
| `MissingManifestError` | Rust file submitted without `cargo_toml` path |

---

## What's Not Done Yet

From the original Plan A proposal — these were deferred:

- Typed `HandlerContext` argument for Python handlers (handler DX improvement)
- Calibration + transpilation metadata emission
- Structured error taxonomy for execution failures
- `BackendAdapter` plugin interface
- Adaptive polling with heartbeat

From the ingestion PoC scope — deferred to post-PoC:

- OCI containers per language/SDK version (isolation)
- Resource Broker routing based on `CircuitMetadata`
- Cirq, Julia (Yao.jl), Q# support
- QIR as secondary export target
- Dashboard language indicator

---

## Quick Reference — Key Entry Points

| Need | Go to |
|---|---|
| How a file gets detected | `src/ingestion/detectors.py` → `detect_language()` |
| How conversion paths are resolved | `src/ingestion/graph.py` → `ConversionGraph.convert()` |
| How C++/Rust is compiled | `src/ingestion/subprocess_runner.py` |
| Full ingestion orchestration | `src/ingestion/pipeline.py` → `ingest()` |
| Where Prepare step branches on `ir_payload` | `src/mock_slurm/executor.py` |
| Prefect task wiring | `src/prefect_flow/tasks.py` → `ingest_job()` |
| Example circuits | `handlers/` directory |
| Demo script | `run_handlers.py` |
