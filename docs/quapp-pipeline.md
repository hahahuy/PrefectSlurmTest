# Quapp Pipeline — Confirmed Reference

> **Status:** ✅ Complete — all unknowns resolved across 5 probe runs (March 2026).
> **Source files:** `handler_probe_v1.py`, `handler_probe_v3.py`, `handler_probe_v4.py`
> **Live handler:** `src/test/handler.py`

---

## The Contract

Every Quapp function defines exactly two entry points in `handler.py`:

```python
def processing(invocation_input):
    # Build and return a circuit. NEVER execute it here.
    ...
    return qc  # qiskit.QuantumCircuit

def post_processing(job_result):
    # Transform the backend result into any JSON-serialisable object.
    ...
    return {...}
```

The platform calls `processing()` → submits the circuit to the backend → calls `post_processing()` with the result. The return value of `post_processing()` appears in the **JSON tab** of the job result UI.

---

## `invocation_input`

| Property | Value |
|----------|-------|
| Python type | `dict` |
| Keys | Exactly what you send as JSON — nothing added or removed by the server |
| Value types | Preserved as-is: JSON numbers → `int`/`float`, JSON strings → `str` |

**Standard payload for this project:**
```json
{
  "qubit_number": 2,
  "qubit_name": "q",
  "classical_bit_number": 2,
  "classical_bit_name": "c"
}
```

**⚠️ Inner-quote warning:** Sending `"qubit_name": "'q'"` (with inner single-quotes) makes Python receive the 3-character string `'q'` — Qiskit accepts it but the register is named `'q'` not `q`. Always send clean strings.

---

## `job_result`

| Property | Value |
|----------|-------|
| Python type | `qiskit.result.result.Result` — **native Qiskit, no platform wrapper** |
| Module | `qiskit.result.result` |

### Confirmed attributes

| Attribute / Method | Type | Notes |
|--------------------|------|-------|
| `.get_counts()` | `dict[str, int]` | Bitstring keys e.g. `{"00": 6, "11": 4}`. **⚠️ See JSON tab quirk below.** |
| `.status` | `str` | `"COMPLETED"` |
| `.success` | `bool` | `True` |
| `.job_id` | `str` | UUID |
| `.backend_name` | `str` | `"aer_simulator"` (logical name) |
| `.time_taken` | `float` | Wall-clock seconds for full execution |
| `.to_dict()` | `dict` | Full nested result; raw counts use hex keys `"0x0"`, `"0x1"` |
| `.results` | `list[ExperimentResult]` | `.results[0].shots = 10` |
| `.shots` | ❌ | **Not a top-level attr** — use `sum(get_counts().values())` |
| `.get_memory()` | ❌ | Raises `QiskitError` — needs `memory=True`, not available on Quapp |
| `.get_statevector()` | ❌ | Not available for shot-based runs |
| `.get_unitary()` | ❌ | Not available for shot-based runs |

### Full `dir()` listing
```
_get_experiment  _metadata  backend_name  backend_version  data  date
from_dict  get_counts  get_memory  get_statevector  get_unitary
header  job_id  qobj_id  results  status  success  to_dict
```

---

## Platform Behaviour

### Output / Logging

| Channel | Behaviour |
|---------|-----------|
| `print()` | **Completely discarded.** Never appears anywhere. Job Logs = `"non"`. |
| `post_processing()` return | Appears in the **JSON tab** of the job result UI |
| Histogram tab | Quapp UI converts `get_counts()` values to probabilities — display only |

### ⚠️ JSON Tab Rendering Quirk

When `get_counts()` returns a dict with numeric-string keys (`"0"`, `"1"`, `"00"`, etc.), Quapp's JSON serialiser renders it as `[]` (empty array) instead of `{}`.

**Fix:** prefix all keys before returning:
```python
counts_safe = {"s_" + state: cnt for state, cnt in counts.items()}
```
Any non-numeric prefix works. This makes the serialiser treat it as a proper JSON object.

### Backend

| Property | Value |
|----------|-------|
| Logical device name | `aer_simulator` |
| Actual backend | `aer_simulator_gpu` (NVIDIA DGX V100, 4 GPUs) |
| Qiskit Aer version | `0.13.3` |
| Method for Clifford circuits | `stabilizer` (fast, scales to large qubit counts) |
| Method for non-Clifford circuits | `statevector` or `MPS` |
| Noise model | `ideal` (noiseless) |
| Default shots | `10` |

---

## Error Behaviour

Three distinct error classes with different failure points:

| Error class | Example | Deploy | Failure point | Job output |
|-------------|---------|--------|---------------|------------|
| **Module-level exception** | `TypeError` in top-level code | ❌ **UNSUCCESSFUL** | Deploy `Completion` stage | None — no job created |
| **Exception in `processing()`** | `KeyError`, `ValueError`, etc. | ✅ | `__prepare_circuit` (~3ms) | `{"message": "Error when prepare circuit", "exception": "<str(exc)>"}` |
| **Wrong return type** | `return None` instead of `QuantumCircuit` | ✅ | `__prepare_circuit` | Same error envelope |

**Error JSON structure** (for cases 2 and 3):
```json
{
  "message": "Error when prepare circuit",
  "exception": "<str(exception)>"
}
```
- No Python traceback, no line numbers, no stack frames
- `exception` field = `str()` of the Python exception object
  - `KeyError('foo')` → `"'foo'"` (KeyError's `__str__` adds extra quotes)
  - `TypeError('...')` → the type error message string
- `post_processing()` is **never called** when `processing()` fails

---

## Confirmed Working Handler

```python
from qiskit import QuantumCircuit, QuantumRegister, ClassicalRegister


def processing(invocation_input):
    qubit_name = invocation_input['qubit_name']
    clbit_name = invocation_input['classical_bit_name']

    # Guard against accidental inner-quote payload  e.g. "'q'" → "q"
    if qubit_name.startswith("'") and qubit_name.endswith("'"):
        qubit_name = qubit_name[1:-1]
    if clbit_name.startswith("'") and clbit_name.endswith("'"):
        clbit_name = clbit_name[1:-1]

    qr = QuantumRegister(invocation_input['qubit_number'], qubit_name)
    cr = ClassicalRegister(invocation_input['classical_bit_number'], clbit_name)

    qc = QuantumCircuit(qr, cr)
    qc.h(qr)
    qc.measure(qr, cr)

    return qc  # never execute here


def post_processing(job_result):
    counts      = job_result.get_counts()   # dict[str, int]
    total_shots = sum(counts.values())      # .shots not a top-level attr

    # Prefix keys to prevent Quapp JSON-tab array-rendering quirk
    counts_safe = {"s_" + state: cnt for state, cnt in counts.items()}
    probs_safe  = {"s_" + state: round(cnt / total_shots, 6)
                   for state, cnt in sorted(counts.items())}

    return {
        "counts":        counts_safe,
        "probabilities": probs_safe,
        "total_shots":   total_shots,
        "status":        job_result.status,
        "success":       job_result.success,
        "backend":       job_result.backend_name,
        "job_id":        job_result.job_id,
        "time_taken_s":  round(job_result.time_taken, 4),
    }
```

**Invoke with:**
```json
{
  "qubit_number": 2,
  "qubit_name": "q",
  "classical_bit_number": 2,
  "classical_bit_name": "c"
}
```

**Expected JSON tab output:**
```json
{
  "counts":        {"s_00": 5, "s_11": 5},
  "probabilities": {"s_00": 0.5, "s_11": 0.5},
  "total_shots":   10,
  "status":        "COMPLETED",
  "success":       true,
  "backend":       "aer_simulator",
  "job_id":        "...",
  "time_taken_s":  0.44
}
```

---

## Probe History (summary)

| Round | What it tested | Key finding |
|-------|---------------|-------------|
| 1 — `handler_probe_v1.py` (print-based) | General dump | `print()` is completely silent — Job Logs = `"non"` |
| 1b — `handler_probe_v1.py` (return-based) | Full `job_result` introspection | `job_result` = native `qiskit.result.result.Result`; `get_counts()` = `dict[str,int]` bitstring keys |
| 4-S1 — `handler_probe_v4.py` Scenario 1 | KeyError in `processing()` | Error JSON `{"message":"Error when prepare circuit","exception":"..."}`, 3ms, `post_processing()` skipped |
| 4-S2 — `handler_probe_v4.py` Scenario 2 | TypeError at module level | **Deploy fails** — Completion = UNSUCCESSFUL, no jobs possible |
| 4-S3 — `handler_probe_v4.py` Scenario 3 | `processing()` returns `None` | Deploy succeeds; same error envelope at `__prepare_circuit` |
| v4 neutral run | `get_counts()` serialisation | `"counts": []` revealed JSON tab renders numeric-string-key dicts as arrays |
