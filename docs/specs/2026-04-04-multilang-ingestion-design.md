# Multi-Language Ingestion Pipeline — PoC Design

**Date:** 2026-04-04  
**Status:** Approved  
**Scope:** Proof of concept — Python + C++ + Rust  
**Target IR:** OpenQASM 3  

---

## Overview

Extend PrefectSlurmTest to accept quantum programs written in Python (Qiskit), C++ (CUDA-Q), and Rust (roqoqo), normalising all inputs to OpenQASM 3 before the existing P-E-A-F pipeline. The core mechanism is a directed conversion graph where nodes are quantum program representations and edges are converter functions. The P-E-A-F pipeline never sees the source language — it only consumes a language-agnostic `NormalizedJobSpec`.

---

## Architecture

### Conversion Graph

A directed graph where:
- **Nodes** = quantum program representations (`qiskit`, `cuda_q`, `roqoqo`, `openqasm2`, `openqasm3`)
- **Edges** = converter functions registered between node pairs
- **Target** = `openqasm3` (canonical IR for all downstream processing)
- **Path resolution** = BFS shortest path from detected source node to `openqasm3`

The graph is **directed, not undirected**. Conversion loses information (pulse-level metadata, SDK annotations). Reverse edges do not exist unless explicitly registered. Adding a new SDK = `register_node()` + `register_edge()` — no changes to ingestion pipeline logic.

#### PoC edge registry

| From | To | Converter | Notes |
|---|---|---|---|
| `qiskit` | `openqasm3` | `qiskit.qasm3.dumps(circuit)` | In-process, Qiskit ≥ 1.0 |
| `cuda_q` | `openqasm3` | Subprocess stdout capture | C++ binary emits QASM3 |
| `roqoqo` | `openqasm2` | Subprocess stdout capture | No direct QASM3 exporter |
| `openqasm2` | `openqasm3` | `openqasm3` lib upgrade pass | 2nd hop for Rust path |

#### BFS path examples

- Qiskit job: `qiskit → openqasm3` (1 hop)
- Rust job: `roqoqo → openqasm2 → openqasm3` (2 hops, resolved automatically)
- Post-PoC Cirq job: `cirq → qiskit → openqasm3` (2 hops via bridge)

#### API contract

```python
graph.register_node("qiskit")
graph.register_edge(
    from_node="qiskit",
    to_node="openqasm3",
    converter=qiskit_to_qasm3
)

result = graph.convert(
    payload=raw_input,  # QuantumCircuit for qiskit; str for QASM2/QASM3; bytes for subprocess paths
    from_node="roqoqo",
    to_node="openqasm3"   # BFS finds path automatically
)
# result is always a str (OpenQASM 3 text)
```

Each converter is responsible for accepting the correct payload type for its source node. The `pipeline.py` orchestrator ensures the right payload type is passed based on the detected source language.

---

### Language Detection

File fingerprinting at ingestion entry point:

1. File extension (`.py`, `.cpp`, `.rs`)
2. Magic bytes / shebang
3. Import/include scan (`import qiskit`, `#include <cudaq.h>`, `use roqoqo`)

Detection result → source node name for graph lookup. Unknown format → `IngestionError` with unsupported format message.

---

### Subprocess Execution Model (C++ and Rust)

C++ and Rust programs follow a stdout contract: emit OpenQASM 2 or 3 to `stdout`, errors to `stderr`, exit 0 on success.

**C++ path:**
```
receive .cpp → g++ -O2 compile → run binary (timeout 30s) → capture stdout → QASM3 string
```

**Rust path:**
```
receive .rs + Cargo.toml → cargo build --release → run binary (timeout 30s) → capture stdout → QASM2 string
```

If `Cargo.toml` is absent, ingestion fails with `MissingManifestError` before compilation is attempted.

**Failure modes caught:**

| Error | Type |
|---|---|
| Compile failure | `CompileError` (includes stderr) |
| Process timeout | `TimeoutError` |
| Non-zero exit | `RuntimeError` |
| Empty stdout | `EmptyOutputError` |

---

### NormalizedJobSpec

Language-agnostic payload produced by the ingestion pipeline and consumed by Prefect/P-E-A-F. `source_lang` is retained for logging only — P-E-A-F reads `ir_payload` exclusively.

```json
{
  "job_id": "uuid4",
  "source_lang": "roqoqo",
  "ir_format": "openqasm3",
  "ir_payload": "OPENQASM 3.0;\n...",
  "metadata": {
    "num_qubits": 5,
    "gate_depth": 42,
    "t_gate_count": 7
  },
  "shots": 1024,
  "submitted_at": "ISO8601"
}
```

---

### Metadata Extraction

After QASM3 normalisation, parse the circuit to extract:
- `num_qubits` — qubit register count
- `gate_depth` — longest gate path (use Qiskit as parser backend, not raw openqasm3 lib)
- `t_gate_count` — T-gate count (relevant for fault-tolerant cost estimation)

Metadata feeds the future Resource Broker. For the PoC it is captured and stored but not used for routing.

---

### Integration with Existing P-E-A-F

```
Prefect flow.py (unchanged)
  └── tasks.py: ingestion task added as pre-step
        └── pipeline.py: detect → graph.convert → metadata → NormalizedJobSpec
  └── tasks.py: submit_job (unchanged, receives NormalizedJobSpec)
        └── executor.py: Prepare step modified
              → load circuit from ir_payload via qasm3.loads()
              → replaces direct Python handler call
              Execute / Analyse / Finalize: unchanged
```

`flow.py` topology is untouched. The only breaking change is `executor.py` Prepare step.

---

## File Change Surface

| File | Status | What changes |
|---|---|---|
| `src/ingestion/graph.py` | **NEW** | ConversionGraph — nodes, edges, BFS, convert() |
| `src/ingestion/detectors.py` | **NEW** | Language fingerprinting |
| `src/ingestion/subprocess_runner.py` | **NEW** | Compile + run C++/Rust, error handling |
| `src/ingestion/converters/qiskit_to_qasm3.py` | **NEW** | `qiskit.qasm3.dumps()` wrapper |
| `src/ingestion/converters/qasm2_to_qasm3.py` | **NEW** | openqasm3 upgrade pass |
| `src/ingestion/converters/cuda_q_subprocess.py` | **NEW** | CUDA-Q subprocess runner |
| `src/ingestion/converters/roqoqo_subprocess.py` | **NEW** | roqoqo subprocess runner |
| `src/ingestion/pipeline.py` | **NEW** | Orchestrates detect → convert → metadata → spec |
| `src/ingestion/models.py` | **NEW** | NormalizedJobSpec dataclass + error types |
| `src/mock_slurm/executor.py` | **MODIFIED** | Prepare step: QASM3 intake via `qasm3.loads()` |
| `src/prefect_flow/tasks.py` | **MODIFIED** | Add ingestion task before submit_job |
| `src/prefect_flow/flow.py` | unchanged | — |
| `src/mock_slurm/scheduler.py` | unchanged | — |
| `src/dashboard/server.py` | unchanged | — |

---

## Risks

| Risk | Severity | Mitigation |
|---|---|---|
| CUDA-Q QASM3 emitter gaps (mid-circuit measurement) | High | Pin CUDA-Q version; add gate output validation step |
| roqoqo silently drops custom gates in QASM2 export | High | Gate whitelist check before accepting Rust job |
| `cargo build` cold cache (2–3 min) | Medium | Pre-warm cache keyed on Cargo.lock hash; 5min timeout for PoC |
| QASM3 depth computation via openqasm3 lib | Medium | Use Qiskit transpiler as parser backend for metadata pass |
| executor.py Prepare change | Low | Well-contained; Python jobs still work via Qiskit converter path |
| BFS graph correctness | Low | Small graph (5 nodes); all paths unit-testable exhaustively |

---

## Host Dependencies

| Dependency | Status | Notes |
|---|---|---|
| `qiskit ≥ 1.0` | Already present | `qasm3.dumps()` available |
| `openqasm3` | `pip install openqasm3` | QASM2→QASM3 upgrade pass |
| `g++` / `clang++` | `dnf install gcc-c++` | C++ subprocess compilation |
| `cargo` / `rustc` | `rustup install stable` | Rust subprocess compilation |
| `cuda-quantum` | `pip install cuda-quantum` | C++ SDK; GPU not required for PoC |
| Docker / Podman | **Not needed** | OCI containers deferred to production |

---

## Scope Boundary

**In scope (PoC):**
- Python/Qiskit, C++/CUDA-Q, Rust/roqoqo ingestion
- Directed conversion graph with BFS
- OpenQASM 3 as canonical IR
- Basic metadata extraction (qubits, depth, T-count)
- P-E-A-F QASM3 intake (executor.py Prepare)
- Unit and integration tests

**Out of scope (post-PoC):**
- OCI containers per language
- Resource broker routing
- QPU adapter (IonQ / IBM)
- Cirq, Julia (Yao.jl), Q# support
- QIR as secondary target
- GPU execution
- Dashboard language indicator

---

## Effort Estimate

| Component | Days |
|---|---|
| ConversionGraph + BFS | 1d |
| Language detector | 0.5d |
| Qiskit → QASM3 converter | 0.5d |
| QASM2 → QASM3 converter | 0.5d |
| Subprocess runner — C++ | 1.5d |
| Subprocess runner — Rust | 1.5d |
| Metadata extraction | 1d |
| executor.py Prepare change | 1d |
| tasks.py wiring | 0.5d |
| Tests | 2d |
| **Total** | **~10d (2 weeks)** |

**Build order:** ConversionGraph → detector → Qiskit+QASM2 converters → C++/Rust subprocesses (parallel) → metadata → executor.py → tasks.py → tests.

---

## Post-PoC Path

1. Wrap subprocess runners in OCI containers per (language × SDK version)
2. Add Resource Broker reading `NormalizedJobSpec.metadata` for HPC vs QPU routing
3. Register Cirq → Qiskit edge (1 edge, no pipeline changes)
4. Add QIR as secondary export target for fault-tolerant backends
