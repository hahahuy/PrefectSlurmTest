"""
quapp_local.py - Local Quapp Pipeline Simulator
================================================
Replicates the Quapp cloud execution pipeline locally so any handler
can be developed and debugged offline without deploying to the platform.

USAGE
-----
    python src/test/quapp_local.py <handler_path>

EXAMPLES
--------
    python src/test/quapp_local.py src/test/handler.py
    python src/test/quapp_local.py src/QEC-dummy/handler/handler_qec.py
    python src/test/quapp_local.py src/SuppressQE/handler/handler_suppress.py

PIPELINE (mirrors real Quapp logs from probe_v5)
-------------------------------------------------
    [start]
      - [LOG] Handle Invocation: start
      - [LOG] PREPARATION_TRIGGERED
      - call processing(invocation_input)
            success -> [LOG] Circuit prepared: {n} qubits, depth {d}
                       [LOG] PREPARATION_PASSED
            failure -> [LOG] PREPARATION_FAILED: {error}  -> exit
      - transpile(qc, backend)
      - [LOG] Executing on {device} ({shots} shots)...
      - backend.run(qc, shots=shots).result()
      - [LOG] Backend completed in {t:.3f}s
      - [LOG] Execute post_processing()
      - call post_processing(job_result)
            success -> [LOG] FINALIZATION_PASSED
            failure -> [LOG] FINALIZATION_FAILED: {error}
      - [LOG] Job status: DONE | FAILED
        [LOG] Total time: {total:.3f}s
"""

import importlib.util
import inspect
import json
import os
import sys
import time
import traceback
from datetime import datetime

from quapp_utils import (
    HandlerContext, QuappResult,
    PreparationError, PostProcessingError,
    extract_analysis,
)

# -- Qiskit / Aer imports -----------------------------------------------------
try:
    from qiskit import QuantumCircuit, transpile
    from qiskit_aer import AerSimulator
    from qiskit_aer.backends import QasmSimulator, StatevectorSimulator
    from qiskit.visualization import plot_histogram
    import matplotlib
    import matplotlib.pyplot as plt
except ImportError as e:
    print(f"[ERROR] Missing dependency: {e}")
    print("  Install with: pip install qiskit qiskit-aer matplotlib")
    sys.exit(1)


# =============================================================================
# Logging helpers (mimic Quapp ConsoleJobLog format)
# =============================================================================

def _ts():
    """Return current timestamp string in Quapp log format."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log_info(msg):
    print(f"[{_ts()}] [INFO]  {msg}")


def log_debug(msg):
    print(f"[{_ts()}] [DEBUG] {msg}")


def log_warn(msg):
    print(f"[{_ts()}] [WARN]  {msg}")


def log_error(msg):
    print(f"[{_ts()}] [ERROR] {msg}")


def section(title):
    """Print a section separator header."""
    width = 60
    print()
    print("-" * width)
    print(f"  {title}")
    print("-" * width)


# =============================================================================
# Device menu
# =============================================================================

DEVICES = {
    1:  ("aer_simulator",                       lambda: AerSimulator()),
    2:  ("aer_simulator_statevector",            lambda: AerSimulator(method='statevector')),
    3:  ("qasm_simulator",                       lambda: QasmSimulator()),
    4:  ("aer_simulator_unitary",                lambda: AerSimulator(method='unitary')),
    5:  ("aer_simulator_density_matrix",         lambda: AerSimulator(method='density_matrix')),
    6:  ("statevector_simulator",                lambda: StatevectorSimulator()),
    7:  ("aer_simulator_stabilizer",             lambda: AerSimulator(method='stabilizer')),
    8:  ("aer_simulator_matrix_product_state",   lambda: AerSimulator(method='matrix_product_state')),
    9:  ("aer_simulator_extended_stabilizer",    lambda: AerSimulator(method='extended_stabilizer')),
    10: ("aer_simulator_superop",                lambda: AerSimulator(method='superop')),
}


def _wrap_legacy_prep(fn):
    """
    If circuit_preparation_fn takes zero arguments (old signature),
    wrap it so it accepts a HandlerContext and ignores it.
    Handlers that already accept ctx are returned unchanged.
    """
    if len(inspect.signature(fn).parameters) == 0:
        return lambda ctx: fn()
    return fn


def prompt_device():
    """Interactively prompt for a device selection. Returns (name, backend_factory)."""
    print()
    print("Available devices:")
    for num, (name, _) in DEVICES.items():
        print(f"  {num:2d}. {name}")
    print()
    while True:
        raw = input("Select device [1-10, default 1]: ").strip()
        if raw == "":
            raw = "1"
        try:
            choice = int(raw)
            if choice in DEVICES:
                name, factory = DEVICES[choice]
                print(f"  -> Selected: {name}")
                return name, factory
            else:
                print(f"  [!] Invalid choice '{raw}'. Enter a number between 1 and 10.")
        except ValueError:
            print(f"  [!] Invalid input '{raw}'. Enter a number between 1 and 10.")


def prompt_shots():
    """Interactively prompt for shot count. Returns int."""
    print()
    while True:
        raw = input("Shots (10-8000) [default 1024]: ").strip()
        if raw == "":
            return 1024
        try:
            shots = int(raw)
            if 10 <= shots <= 8000:
                print(f"  -> Shots: {shots}")
                return shots
            else:
                print(f"  [!] Shots must be between 10 and 8000. Got: {shots}")
        except ValueError:
            print(f"  [!] Invalid input '{raw}'. Enter an integer between 10 and 8000.")


# =============================================================================
# Payload input
# =============================================================================

def prompt_payload():
    """
    Prompt for a JSON payload. Collects lines until two consecutive newlines,
    then parses. Re-prompts on JSONDecodeError.
    """
    print()
    print("Paste JSON payload (press Enter twice when done):")
    while True:
        lines = []
        blank_count = 0
        while True:
            try:
                line = input()
            except EOFError:
                break
            if line == "":
                blank_count += 1
                if blank_count >= 2:
                    break
            else:
                blank_count = 0
                lines.append(line)

        raw = "\n".join(lines).strip()
        if not raw:
            print("  [!] Empty payload. Please enter valid JSON.")
            print("Paste JSON payload (press Enter twice when done):")
            continue
        try:
            payload = json.loads(raw)
            print(f"  -> Payload parsed: {len(raw)} chars, "
                  f"{len(payload)} top-level key(s): {list(payload.keys())[:5]}")
            return payload
        except json.JSONDecodeError as exc:
            print(f"  [!] JSON parse error: {exc}")
            print("  Please re-enter the JSON payload.")
            print("Paste JSON payload (press Enter twice when done):")


# =============================================================================
# Handler loading
# =============================================================================

def load_handler(path):
    """
    Dynamically load a handler module from a file path.

    Supports two naming conventions:
      - Legacy (quapp_local): ``processing(payload)`` / ``post_processing(result)``
      - Main quapp contract:  ``circuit_preparation_fn()`` / ``post_processing_fn(result)``

    Returns (prep_fn, post_fn, contract) where contract is "legacy" or "main",
    or exits on error.
    """
    if not os.path.isfile(path):
        print(f"[ERROR] Handler file not found: {path}")
        sys.exit(1)

    spec = importlib.util.spec_from_file_location("handler", path)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception:
        print(f"[ERROR] Failed to import handler module '{path}':")
        traceback.print_exc()
        sys.exit(1)

    # Determine preparation function
    if hasattr(module, "circuit_preparation_fn"):
        prep_fn = module.circuit_preparation_fn
        contract = "main"
    elif hasattr(module, "processing"):
        prep_fn = module.processing
        contract = "legacy"
    else:
        print(f"[ERROR] Handler '{path}' must define 'circuit_preparation_fn' or 'processing'")
        sys.exit(1)

    # Determine post-processing function
    if hasattr(module, "post_processing_fn"):
        post_fn = module.post_processing_fn
    elif hasattr(module, "post_processing"):
        post_fn = module.post_processing
    else:
        print(f"[ERROR] Handler '{path}' must define 'post_processing_fn' or 'post_processing'")
        sys.exit(1)

    return prep_fn, post_fn, contract


# =============================================================================
# Output helpers
# =============================================================================

def show_circuit(qc):
    """Draw circuit as matplotlib figure; fall back to text if >20 qubits."""
    section("Circuit Diagram")
    n_qubits = qc.num_qubits

    if n_qubits > 20:
        print(f"  (circuit has {n_qubits} qubits - showing text fallback below)")
        print()
        try:
            print(qc.draw('text'))
        except Exception as exc:
            print(f"  [WARN] Text draw failed: {exc}")
    else:
        try:
            qc.draw('mpl')
            plt.tight_layout()
            plt.show()
        except Exception as exc:
            log_warn(f"Matplotlib circuit draw failed ({exc}), falling back to text.")
            try:
                print(qc.draw('text'))
            except Exception as exc2:
                print(f"  [WARN] Text draw also failed: {exc2}")


def show_histogram(job_result, is_placeholder=False):
    """Plot histogram and print a plain-text count table."""
    section("Measurement Histogram")

    try:
        counts = job_result.get_counts()
    except Exception as exc:
        print(f"  [WARN] get_counts() failed: {exc}")
        if is_placeholder:
            print("  (placeholder circuit - Option C handler)")
        return

    if is_placeholder:
        print("  Note: placeholder circuit - Option C handler")
        print("        Real results are in the JSON Output section below.")
        print()

    # Matplotlib histogram
    try:
        fig, ax = plt.subplots()
        plot_histogram(counts, ax=ax)
        if is_placeholder:
            ax.set_title("Placeholder circuit histogram (Option C handler)")
        plt.tight_layout()
        plt.show()
    except Exception as exc:
        log_warn(f"Histogram plot failed: {exc}")

    # Plain-text table
    total = sum(counts.values())
    print()
    print(f"  {'State':<12}  {'Count':>6}  {'Probability':>12}")
    print(f"  {'------':<12}  {'-----':>6}  {'-----------':>12}")
    for state in sorted(counts.keys()):
        cnt  = counts[state]
        prob = cnt / total if total > 0 else 0.0
        print(f"  {state:<12}  {cnt:>6}  {prob:>12.4f}")
    print(f"\n  Total shots: {total}")


def show_json_output(result):
    """Pretty-print the post_processing() return value."""
    section("JSON Output")
    try:
        print(json.dumps(result, indent=2, default=str))
    except Exception as exc:
        print(f"  [WARN] JSON serialisation failed: {exc}")
        print(f"  Raw result: {result!r}")


def show_analysis_summary(analysis: dict):
    """Print the ANALYSIS stage metrics as a table."""
    section("ANALYSIS Summary")
    rows = [
        ("provider_job_id",      analysis.get("provider_job_id",      "—")),
        ("job_status",           analysis.get("job_status",           "—")),
        ("execution_time_ms",    analysis.get("execution_time_ms",    "—")),
        ("shots",                analysis.get("shots",                "—")),
        ("histogram_keys",       len(analysis.get("histogram",        {}))),
        ("transpiler_version",   analysis.get("transpiler_version",   "—")),
        ("circuit_depth_before", analysis.get("circuit_depth_before", "—")),
        ("circuit_depth_after",  analysis.get("circuit_depth_after",  "—")),
        ("swap_count",           analysis.get("swap_count",           "—")),
        ("qubit_layout",         analysis.get("qubit_layout",         "—")),
        ("calibration_snapshot", "present" if analysis.get("calibration_snapshot") else "—"),
    ]
    for label, value in rows:
        print(f"  {label:<24}  {value}")


# =============================================================================
# Pipeline execution
# =============================================================================

def _is_placeholder(qc):
    """Heuristic: 1-qubit circuit named 'placeholder' = Option C handler."""
    return qc.num_qubits == 1 and qc.name == "placeholder"


def run_pipeline(handler_path, device_name, backend_factory, shots, payload):
    """
    Execute the Quapp-style pipeline (4 stages locally):
      1. PREPARATION  — prep_fn() / prep_fn(payload)  → QuantumCircuit
      2. EXECUTION    — transpile + backend.run()
      3. ANALYSIS     — extract histogram, execution_time, shots, job_status
      4. FINALIZATION — post_fn(result) → JSON-serialisable dict
    """
    from quapp_utils import set_payload

    total_start = time.perf_counter()
    job_status  = "DONE"
    post_result = None
    qc_to_draw  = None
    job_result  = None
    analysis    = {}

    print()
    print("=" * 62)
    print("  Quapp Local Simulator")
    print(f"  Handler : {handler_path}")
    print(f"  Device  : {device_name}")
    print(f"  Shots   : {shots}")
    print("=" * 62)
    print()

    # -- Load handler ----------------------------------------------------------
    processing_fn, post_processing_fn, contract = load_handler(handler_path)

    # -- Stage 1: PREPARATION --------------------------------------------------
    log_info("Handle Invocation: start")
    log_debug("PREPARATION_TRIGGERED")

    set_payload(payload)   # inject payload for legacy circuit_preparation_fn() callers

    # Build HandlerContext for typed contract
    ctx = HandlerContext(
        input=payload,
        shots=shots,
        device_name=device_name,
        provider_tag=device_name,
        job_id="local",
        callback_url=None,
    )

    try:
        if contract == "legacy":
            qc = processing_fn(payload)
        else:
            qc = _wrap_legacy_prep(processing_fn)(ctx)
    except Exception as exc:
        err = PreparationError(
            stage="preparation",
            message=str(exc),
            recovery_hint="Fix circuit_preparation_fn — it raised an exception.",
        )
        log_error(f"PREPARATION_FAILED: {err.message}")
        traceback.print_exc()
        log_info("Job status: FAILED")
        elapsed = time.perf_counter() - total_start
        log_info(f"Total time: {elapsed:.3f}s")
        print(f"\n-- Total completion time: {elapsed:.3f}s --")
        return

    if not isinstance(qc, QuantumCircuit):
        actual_type = type(qc).__name__
        log_error(f"Invalid circuit type: {actual_type}")
        log_error("PREPARATION_FAILED: preparation function must return a QuantumCircuit")
        log_info("Job status: FAILED")
        elapsed = time.perf_counter() - total_start
        log_info(f"Total time: {elapsed:.3f}s")
        print(f"\n-- Total completion time: {elapsed:.3f}s --")
        return

    log_debug(f"Circuit prepared: {qc.num_qubits} qubits, depth {qc.depth()}")
    log_info("PREPARATION_PASSED")
    qc_to_draw = qc
    is_placeholder_circuit = _is_placeholder(qc)

    # -- Stage 2: EXECUTION ----------------------------------------------------
    try:
        backend = backend_factory()
    except Exception as exc:
        log_error(f"Backend instantiation failed: {exc}")
        log_info("Job status: FAILED")
        elapsed = time.perf_counter() - total_start
        log_info(f"Total time: {elapsed:.3f}s")
        print(f"\n-- Total completion time: {elapsed:.3f}s --")
        return

    log_info(f"Executing on {device_name} ({shots} shots)...")

    try:
        tqc          = transpile(qc, backend=backend, optimization_level=1)
        exec_start   = time.perf_counter()
        job_result   = backend.run(tqc, shots=shots).result()
        exec_elapsed = time.perf_counter() - exec_start
    except Exception as exc:
        log_error(f"Execution failed: {exc}")
        traceback.print_exc()
        job_status = "FAILED"
        log_info(f"Job status: {job_status}")
        elapsed = time.perf_counter() - total_start
        log_info(f"Total time: {elapsed:.3f}s")
        print(f"\n-- Total completion time: {elapsed:.3f}s --")
        return

    log_info(f"Backend completed in {exec_elapsed:.3f}s")

    # -- Stage 3: ANALYSIS -----------------------------------------------------
    log_debug("ANALYSIS_TRIGGERED")
    analysis = extract_analysis(
        job_result, exec_elapsed, shots,
        backend=backend,
        original_circuit=qc,
        transpiled_circuit=tqc,
    )
    log_debug(f"histogram keys: {len(analysis['histogram'])}, "
              f"execution_time_ms: {analysis['execution_time_ms']}, "
              f"shots: {analysis['shots']}")
    log_info("ANALYSIS_PASSED")

    # -- Stage 4: FINALIZATION -------------------------------------------------
    log_info("Execute post_processing()")

    quapp_result = QuappResult(
        raw=job_result,
        histogram=analysis["histogram"],
        execution_time=analysis["execution_time_ms"],
        shots=analysis["shots"],
        provider_job_id=analysis["provider_job_id"],
        job_status=analysis["job_status"],
        calibration_snapshot=analysis.get("calibration_snapshot"),
        transpiler_version=analysis.get("transpiler_version"),
        qubit_layout=analysis.get("qubit_layout"),
        circuit_depth_before=analysis.get("circuit_depth_before"),
        circuit_depth_after=analysis.get("circuit_depth_after"),
        swap_count=analysis.get("swap_count"),
    )

    try:
        if contract == "legacy":
            post_result = post_processing_fn(job_result)
        else:
            post_result = post_processing_fn(quapp_result)
        log_info("FINALIZATION_PASSED")
    except Exception as exc:
        err = PostProcessingError(
            stage="finalization",
            message=str(exc),
            recovery_hint="Fix post_processing_fn — it raised an exception.",
        )
        log_error(f"FINALIZATION_FAILED: {err.message}")
        traceback.print_exc()
        job_status = "FAILED"
        log_warn("Continuing to show partial output...")

    # -- Summary ---------------------------------------------------------------
    total_elapsed = time.perf_counter() - total_start
    log_info(f"Job status: {job_status}")
    log_info(f"Total time: {total_elapsed:.3f}s")

    # -- Output sections -------------------------------------------------------
    if qc_to_draw is not None:
        show_circuit(qc_to_draw)

    if job_result is not None:
        show_histogram(job_result, is_placeholder=is_placeholder_circuit)

    show_analysis_summary(analysis)

    if post_result is not None:
        show_json_output(post_result)
    else:
        section("JSON Output")
        print("  (no result - post_processing() failed)")


    print()
    print(f"-- Total completion time: {total_elapsed:.3f}s --")
    print()


# =============================================================================
# Entry point
# =============================================================================

def main():
    # -- Parse CLI argument ----------------------------------------------------
    if len(sys.argv) < 2:
        print("Usage: python quapp_local.py <handler_path>")
        print()
        print("Examples:")
        print("  python src/test/quapp_local.py src/test/handler.py")
        print("  python src/test/quapp_local.py src/QEC-dummy/handler/handler_qec.py")
        sys.exit(1)

    handler_path = sys.argv[1]

    # Resolve path relative to cwd or absolute
    if not os.path.isabs(handler_path):
        handler_path = os.path.join(os.getcwd(), handler_path)

    # Validate handler file exists before prompting
    if not os.path.isfile(handler_path):
        print(f"[ERROR] Handler file not found: {handler_path}")
        sys.exit(1)

    print()
    print("=" * 62)
    print("         Quapp Local Pipeline Simulator")
    print("=" * 62)
    print(f"\n  Handler: {handler_path}")

    # -- Interactive configuration ---------------------------------------------
    device_name, backend_factory = prompt_device()
    shots                        = prompt_shots()
    payload                      = prompt_payload()

    # -- Run pipeline ----------------------------------------------------------
    run_pipeline(handler_path, device_name, backend_factory, shots, payload)


if __name__ == "__main__":
    main()
