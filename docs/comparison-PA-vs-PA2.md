# Plan A vs Plan A-2 — Side-by-Side Comparison

**Plan A** = original `docs/proposal.md` intentions  
**Plan A-2** = what `rust/planA-2` actually built  

---

## Architecture Diagrams

### Plan A — Intended Architecture

```mermaid
flowchart TD
    U[User\n.py handler] --> PF

    subgraph PF["Prefect Flow"]
        SJ[setup_job] --> SUB[submit_job\nhandler_path passed directly]
        SUB --> PS[poll_status]
        PS --> CR[collect_result]
    end

    PF -->|JobSubmit\nhandler_path| MS

    subgraph MS["Mock SLURM — execute_job"]
        PREP["[PREPARE]\n_load_handler\ncircuit_preparation_fn\nHandlerContext  ← planned, not built"]
        EXEC["[EXECUTE]  Aer simulator"]
        ANA["[ANALYSE]  extract counts"]
        FIN["[FINALIZE] post_processing_fn"]
        PREP --> EXEC --> ANA --> FIN
    end
```

### Plan A-2 — Built Architecture

```mermaid
flowchart TD
    U["User\n.py / .cpp / .rs / .qasm"] --> IJ

    subgraph PF["Prefect Flow"]
        IJ["ingest_job  ← NEW\ndetect → convert → metadata\nNormalizedJobSpec"]
        SJ[setup_job]
        SUB["submit_job\nforwards ir_payload"]
        PS[poll_status]
        CR[collect_result]
        SJ --> IJ --> SUB --> PS --> CR
    end

    PF -->|"JobSubmit\nir_payload = QASM3 string"| MS

    subgraph MS["Mock SLURM — execute_job"]
        PREP{"[PREPARE]\nir_payload?"}
        IR["qasm3.loads\nQuantumCircuit  ← NEW path"]
        LH["_load_handler\ncircuit_preparation_fn  ← legacy"]
        EXEC["[EXECUTE]  unchanged"]
        ANA["[ANALYSE]  unchanged"]
        FIN["[FINALIZE] unchanged"]
        PREP -->|yes| IR
        PREP -->|no| LH
        IR --> EXEC
        LH --> EXEC
        EXEC --> ANA --> FIN
    end
```

### Key Structural Difference

```mermaid
flowchart LR
    subgraph PA["Plan A"]
        UA[".py handler"] -->|handler_path| PFA["Prefect\nsetup → submit → poll → collect"]
        PFA -->|"JobSubmit\n{ handler_path }"| EPA["Executor Prepare\n_load_handler\ncircuit_preparation_fn"]
    end

    subgraph PA2["Plan A-2"]
        UB[".py / .cpp / .rs / .qasm"] -->|source_path| PFB["Prefect\nsetup → ingest → submit → poll → collect"]
        PFB -->|"JobSubmit\n{ ir_payload: QASM3 }"| EPB{"Executor Prepare"}
        EPB -->|ir_payload path| NP["qasm3.loads\nQuantumCircuit"]
        EPB -->|legacy path| LP["_load_handler\ncircuit_preparation_fn"]
    end
```

### Conversion Graph — ingest_job() Path Resolution

How `ConversionGraph` resolves the conversion path for each PoC language (BFS from source node to `qasm3`):

```mermaid
flowchart TD
    SRC["source_path"] --> DET["detect_language\nextension + import-scan"]

    DET -->|".py\nimport qiskit"| QK[qiskit]
    DET -->|".cpp / .cu"| CQ[cuda_q]
    DET -->|".rs"| RO[roqoqo]
    DET -->|".qasm\nOPENQASM 2"| Q2[qasm2]
    DET -->|".qasm\nOPENQASM 3"| Q3[qasm3]

    QK -->|"qiskit.qasm3.dumps\nin-process, 1 hop"| Q3
    CQ -->|"g++ compile → ./binary stdout\nsubprocess, 1 hop"| Q3
    RO -->|"cargo build → ./binary stdout\nsubprocess"| Q2
    Q2 -->|"qasm2.loads → qasm3.dumps\nQiskit round-trip"| Q3

    Q3 --> META["extract_metadata\nqasm3.loads → transpile\nnum_qubits · depth · gate_counts"]
    META --> SPEC["NormalizedJobSpec\nqasm3_str · metadata · shots · source_language"]
```

---

## Scope Pivot


|                     | Plan A                                                 | Plan A-2                                                     |
| ------------------- | ------------------------------------------------------ | ------------------------------------------------------------ |
| **Goal**            | Improve handler developer experience                   | Enable multi-language circuit ingestion                      |
| **Why**             | Handlers were hard to write (no types, no IDE support) | Multi-language support is a prerequisite for everything else |
| **Entry for users** | Write better `.py` handlers                            | Submit `.py`, `.cpp`, `.rs`, `.qasm` files                   |


---

## Handler Submission


|                           | Plan A                                      | Plan A-2                                              |
| ------------------------- | ------------------------------------------- | ----------------------------------------------------- |
| Input format              | Python `.py` only                           | Python `.py`, C++ `.cpp`, Rust `.rs`, QASM2/3 `.qasm` |
| How circuit is provided   | `circuit_preparation_fn()` in Python module | File is compiled/parsed; circuit produced externally  |
| `handler_path` field      | Required                                    | Optional — either `handler_path` OR `ir_payload`      |
| New fields in `JobSubmit` | None                                        | `ir_payload: Optional[str]`                           |


---

## Prefect Task Layer


|                     | Plan A                                                  | Plan A-2                                      |
| ------------------- | ------------------------------------------------------- | --------------------------------------------- |
| Tasks               | `setup_job → submit_job → poll_status → collect_result` | Same, plus `ingest_job()` before `submit_job` |
| `setup_job` change  | TypedHandlerContext validation planned                  | Validates `handler_path` XOR `ir_payload`     |
| New task            | —                                                       | `ingest_job(source_path, payload, shots)`     |
| `submit_job` change | None                                                    | Forwards `ir_payload` to `JobSubmit`          |


---

## Executor (Prepare Step)


|                     | Plan A                                              | Plan A-2                                                           |
| ------------------- | --------------------------------------------------- | ------------------------------------------------------------------ |
| Prepare step        | Load `.py` handler, call `circuit_preparation_fn()` | **If `ir_payload`:** `qasm3.loads(ir_payload)` — no handler loaded |
| Legacy handler path | Exists                                              | Still works unchanged                                              |
| Circuit source      | Python module call                                  | QASM3 string deserialized by Qiskit                                |


---

## New Subsystem

Plan A had no new subsystem. Plan A-2 added `src/ingestion/`:

```
src/ingestion/
├── models.py           NormalizedJobSpec, CircuitMetadata, 6 error types
├── graph.py            Directed conversion graph with BFS
├── detectors.py        File fingerprinting (extension + import scan)
├── subprocess_runner.py compile_and_run_cpp / compile_and_run_rust
├── metadata.py         QASM3 parsing → qubit/depth/gate stats
├── pipeline.py         ingest() — orchestrates everything
└── converters/         4 converter functions (one per language)
```

---

## Error Handling


|                    | Plan A                             | Plan A-2                             |
| ------------------ | ---------------------------------- | ------------------------------------ |
| Handler errors     | Planned typed taxonomy (not built) | Ingestion has 6 specific error types |
| Compile failures   | N/A                                | `CompileError(message, stderr)`      |
| Timeout            | N/A                                | `IngestionTimeoutError`              |
| Unknown format     | N/A                                | `UnsupportedFormatError`             |
| Missing Cargo.toml | N/A                                | `MissingManifestError`               |


---

## Tests


|                        | Plan A     | Plan A-2                                                       |
| ---------------------- | ---------- | -------------------------------------------------------------- |
| New unit tests         | None built | 10 test files in `tests/ingestion/` + 4 in `tests/` (IR layer) |
| Integration tests      | None       | `test_integration_ingestion.py` — 3 end-to-end scenarios       |
| Total test files added | 0          | ~14                                                            |


---

## What Plan A Proposed That Is NOT In Plan A-2

These remain on the backlog:


| Plan A Feature                                          | Status                                                  |
| ------------------------------------------------------- | ------------------------------------------------------- |
| Typed `HandlerContext(payload, device, shots)` argument | Not built                                               |
| Calibration + transpilation metadata in job output      | Not built                                               |
| Structured error taxonomy for execution failures        | Not built (ingestion errors done, execution errors not) |
| `BackendAdapter` plugin interface                       | Not built                                               |
| Adaptive polling with exponential backoff + heartbeat   | Not built                                               |


---

## Backward Compatibility

Plan A-2 is **fully backward compatible**:

- `handler_path` still works exactly as before
- All existing Python handlers continue to work without modification
- The `ir_payload` path is a parallel addition, not a replacement
- `flow.py` is unchanged
- Execute / Analyse / Finalize steps are unchanged

