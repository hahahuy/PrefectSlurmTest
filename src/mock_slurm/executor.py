from __future__ import annotations

import base64
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from .models import JobRecord, JobState, StepState

JOBS_DIR = Path("jobs")

_PROCESS_POOL = ProcessPoolExecutor(max_workers=2)


def _run_circuit(qpy_b64: str, shots: int, device: str) -> dict:
    """Execute a quantum circuit in an isolated process.

    Each call gets its own AerSimulator instance in its own OS process,
    so Aer's internal C++ thread pool is never shared across concurrent jobs.
    """
    import base64 as _base64
    import io as _io

    from qiskit import qpy as _qpy, transpile as _transpile  # type: ignore
    from qiskit_aer import AerSimulator as _AerSimulator  # type: ignore

    buf = _io.BytesIO(_base64.b64decode(qpy_b64))
    circuits = _qpy.load(buf)
    if len(circuits) != 1:
        raise ValueError(
            f"Handler processing() must return exactly 1 QuantumCircuit, "
            f"got {len(circuits)}"
        )
    backend = _AerSimulator()
    tqc = _transpile(circuits[0], backend=backend, optimization_level=1)
    result = backend.run(tqc, shots=shots).result()
    return result.to_dict()


def _write_atomic(path: Path, text: str) -> None:
    """Write text to path atomically via a temp file in the same directory."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with open(fd, "w", encoding="utf-8") as f:
            f.write(text)
        Path(tmp).replace(path)
    except Exception:
        Path(tmp).unlink(missing_ok=True)
        raise


def _log(job_dir: Path, step: str, message: str) -> None:
    ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
    line = f"[{ts}] [{step}] {message}\n"
    log_path = job_dir / "steps.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(line)


def _load_handler(handler_path: str):
    """Fresh import of handler module — never cached.

    Returns (module, prep_fn, post_fn, contract) where contract is
    "main"   → circuit_preparation_fn() / post_processing_fn(result)
    "legacy" → processing(payload)      / post_processing(result)
    """
    # Ensure project root is importable so handlers can use quapp_utils et al.
    project_root = str(Path(__file__).parent.parent.parent)
    if project_root not in sys.path:
        sys.path.insert(0, project_root)
    spec = importlib.util.spec_from_file_location("handler", handler_path)
    if spec is None:
        raise FileNotFoundError(f"Handler not found: {handler_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    if hasattr(module, "circuit_preparation_fn"):
        prep_fn  = module.circuit_preparation_fn
        contract = "main"
    elif hasattr(module, "processing"):
        prep_fn  = module.processing
        contract = "legacy"
    else:
        raise AttributeError(
            f"Handler '{handler_path}' must define "
            "'circuit_preparation_fn' or 'processing'"
        )

    if hasattr(module, "post_processing_fn"):
        post_fn = module.post_processing_fn
    elif hasattr(module, "post_processing"):
        post_fn = module.post_processing
    else:
        raise AttributeError(
            f"Handler '{handler_path}' must define "
            "'post_processing_fn' or 'post_processing'"
        )

    return module, prep_fn, post_fn, contract


def execute_job(record: JobRecord, cancel_flag: threading.Event, jobs_dir: Path = JOBS_DIR) -> None:
    """Run prepare → execute → analyse → finalize in the calling thread."""
    from quapp_utils import set_payload, extract_analysis

    job_dir = jobs_dir / str(record.job_id)
    # Wipe stale artifacts from any previous run with the same ID
    if job_dir.exists():
        shutil.rmtree(job_dir)
    job_dir.mkdir(parents=True, exist_ok=True)

    record.state = JobState.RUNNING
    record.started_at = datetime.now(timezone.utc)

    # Load handler once; module-level state is preserved across all stages.
    handler_module = None

    # ── Step 1: prepare ──────────────────────────────────────────
    if cancel_flag.is_set():
        record.state = JobState.CANCELLED
        record.finished_at = datetime.now(timezone.utc)
        return

    step = record.steps[0]
    step.state = StepState.RUNNING
    step.started_at = datetime.now(timezone.utc)

    try:
        if record.ir_payload is not None:
            _log(job_dir, "prepare", "loading circuit from ir_payload (QASM3)")
            from qiskit import qasm3  # type: ignore
            qc = qasm3.loads(record.ir_payload)
            handler_module = None
            contract = "ir"
            _log(job_dir, "prepare", f"circuit loaded: {qc.num_qubits} qubits")
        elif Path(record.handler_path).suffix.lower() != ".py":
            _log(job_dir, "prepare", f"ingesting {record.handler_path}")
            from src.ingestion.pipeline import ingest
            cargo = Path(record.cargo_toml) if record.cargo_toml else None
            spec = ingest(Path(record.handler_path), record.payload, record.shots, cargo)
            from qiskit import qasm3  # type: ignore
            qc = qasm3.loads(spec.qasm3_str)
            handler_module = None
            contract = "ir"
            _log(job_dir, "prepare", f"circuit ingested: {qc.num_qubits} qubits")
        else:
            _log(job_dir, "prepare", f"loading handler: {record.handler_path}")
            handler_module, prep_fn, post_fn, contract = _load_handler(record.handler_path)
            _log(job_dir, "prepare", f"contract: {contract}")

            if contract == "main":
                set_payload(record.payload)
                _log(job_dir, "prepare", "calling circuit_preparation_fn()")
                qc = prep_fn()
            else:
                _log(job_dir, "prepare", "calling processing()")
                qc = prep_fn(record.payload)

        _log(job_dir, "prepare",
             f"circuit: {qc.num_qubits} qubits, depth {qc.depth()}")

        from qiskit import qpy, qasm3  # type: ignore
        buf = io.BytesIO()
        qpy.dump(qc, buf)
        circuit_b64 = base64.b64encode(buf.getvalue()).decode()

        _write_atomic(
            job_dir / "circuit.json",
            json.dumps({
                "qpy_b64": circuit_b64,
                "num_qubits": qc.num_qubits,
                "depth": qc.depth(),
            }),
        )
        _write_atomic(job_dir / "circuit.qasm", qasm3.dumps(qc))
        _log(job_dir, "prepare", "circuit.qasm written (OpenQASM 3)")
        step.state = StepState.COMPLETED
        step.finished_at = datetime.now(timezone.utc)
        step.duration_s = (step.finished_at - step.started_at).total_seconds()
        _log(job_dir, "prepare", f"done in {step.duration_s:.3f}s")

    except Exception as exc:
        step.state = StepState.FAILED
        step.finished_at = datetime.now(timezone.utc)
        step.error = str(exc)
        _log(job_dir, "prepare", f"FAILED: {exc}")
        record.state = JobState.FAILED
        record.error = str(exc)
        record.finished_at = datetime.now(timezone.utc)
        return

    # ── Step 2: execute ──────────────────────────────────────────
    if cancel_flag.is_set():
        record.state = JobState.CANCELLED
        record.finished_at = datetime.now(timezone.utc)
        return

    step = record.steps[1]
    step.state = StepState.RUNNING
    step.started_at = datetime.now(timezone.utc)
    exec_elapsed_s = 0.0

    try:
        _log(job_dir, "execute",
             f"running on {record.device}, {record.shots} shots")

        circuit_data = json.loads((job_dir / "circuit.json").read_text(encoding="utf-8"))
        _log(job_dir, "execute", "dispatching to process pool (Aer-safe)")
        exec_start = time.perf_counter()
        future = _PROCESS_POOL.submit(
            _run_circuit, circuit_data["qpy_b64"], record.shots, record.device
        )
        result_dict = future.result(timeout=120)
        exec_elapsed_s = time.perf_counter() - exec_start
        _write_atomic(job_dir / "result.json", json.dumps(result_dict))
        step.state = StepState.COMPLETED
        step.finished_at = datetime.now(timezone.utc)
        step.duration_s = (step.finished_at - step.started_at).total_seconds()
        _log(job_dir, "execute", f"done in {step.duration_s:.3f}s")

    except Exception as exc:
        step.state = StepState.FAILED
        step.finished_at = datetime.now(timezone.utc)
        step.error = str(exc)
        _log(job_dir, "execute", f"FAILED: {exc}")
        record.state = JobState.FAILED
        record.error = str(exc)
        record.finished_at = datetime.now(timezone.utc)
        return

    # ── Step 3: analyse ──────────────────────────────────────────
    if cancel_flag.is_set():
        record.state = JobState.CANCELLED
        record.finished_at = datetime.now(timezone.utc)
        return

    step = record.steps[2]
    step.state = StepState.RUNNING
    step.started_at = datetime.now(timezone.utc)

    try:
        result_data = json.loads(
            (job_dir / "result.json").read_text(encoding="utf-8")
        )
        from qiskit.result import Result  # type: ignore
        result_obj = Result.from_dict(result_data)

        analysis = extract_analysis(result_obj, exec_elapsed_s, record.shots)
        _write_atomic(job_dir / "analysis.json", json.dumps(analysis))
        _log(job_dir, "analyse",
             f"histogram keys: {len(analysis['histogram'])}, "
             f"execution_time_ms: {analysis['execution_time_ms']}, "
             f"shots: {analysis['shots']}")
        step.state = StepState.COMPLETED
        step.finished_at = datetime.now(timezone.utc)
        step.duration_s = (step.finished_at - step.started_at).total_seconds()
        _log(job_dir, "analyse", f"done in {step.duration_s:.3f}s")

    except Exception as exc:
        step.state = StepState.FAILED
        step.finished_at = datetime.now(timezone.utc)
        step.error = str(exc)
        _log(job_dir, "analyse", f"FAILED: {exc}")
        record.state = JobState.FAILED
        record.error = str(exc)
        record.finished_at = datetime.now(timezone.utc)
        return

    # ── Step 4: finalize ─────────────────────────────────────────
    if cancel_flag.is_set():
        record.state = JobState.CANCELLED
        record.finished_at = datetime.now(timezone.utc)
        return

    step = record.steps[3]
    step.state = StepState.RUNNING
    step.started_at = datetime.now(timezone.utc)

    try:
        if contract == "ir":
            _log(job_dir, "finalize", "ir contract: building output from result")
            counts = result_obj.get_counts()
            total = sum(counts.values())
            output = {
                "counts": counts,
                "probabilities": {s: round(c / total, 4) for s, c in counts.items()},
            }
        else:
            fn_name = "post_processing_fn" if contract == "main" else "post_processing"
            _log(job_dir, "finalize", f"calling {fn_name}()")
            output = post_fn(result_obj)

        _write_atomic(job_dir / "output.json", json.dumps(output))
        step.state = StepState.COMPLETED
        step.finished_at = datetime.now(timezone.utc)
        step.duration_s = (step.finished_at - step.started_at).total_seconds()
        _log(job_dir, "finalize", f"done in {step.duration_s:.3f}s")

        record.state = JobState.COMPLETED
        record.finished_at = datetime.now(timezone.utc)
        _log(job_dir, "finalize", "job COMPLETED")

    except Exception as exc:
        step.state = StepState.FAILED
        step.finished_at = datetime.now(timezone.utc)
        step.error = str(exc)
        _log(job_dir, "finalize", f"FAILED: {exc}")
        record.state = JobState.FAILED
        record.error = str(exc)
        record.finished_at = datetime.now(timezone.utc)
