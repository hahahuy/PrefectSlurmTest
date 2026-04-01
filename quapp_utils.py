"""
quapp_utils — shared helpers for Quapp handler authors.

Import from any handler:
    from quapp_utils import counts_safe, get_payload
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class HandlerContext:
    """Typed argument passed to circuit_preparation_fn(ctx: HandlerContext)."""
    input:          Any
    shots:          int
    device_name:    str
    provider_tag:   str
    job_id:         str
    callback_url:   str | None


@dataclass
class QuappResult:
    """Typed wrapper around a completed job result passed to post_processing_fn."""
    raw:                  Any          # original vendor result object (backward-compat)
    histogram:            dict
    execution_time:       int          # ms
    shots:                int
    provider_job_id:      str
    job_status:           str
    # reproducibility fields (None when not available)
    calibration_snapshot: dict | None
    transpiler_version:   str  | None
    qubit_layout:         list | None
    circuit_depth_before: int  | None
    circuit_depth_after:  int  | None
    swap_count:           int  | None


# ---------------------------------------------------------------------------
# counts_safe
# ---------------------------------------------------------------------------

def counts_safe(counts: dict[str, int]) -> dict[str, int]:
    """
    Prefix every measurement-bitstring key with 's_'.

    Quapp's JSON serialiser treats all-digit-string keys as array indices,
    rendering the result as [] in the UI.  Prefixing forces string-key
    semantics so histograms and tables render correctly.

    Example
    -------
    >>> counts_safe({"00": 512, "11": 512})
    {"s_00": 512, "s_11": 512}
    """
    return {"s_" + k: v for k, v in counts.items()}


# =============================================================================
# Error taxonomy (spec §4.2)
# =============================================================================

class QuappError(Exception):
    """Base class for all typed Quapp pipeline exceptions."""
    def __init__(self, *, stage: str, message: str, recovery_hint: str):
        super().__init__(message)
        self.stage:         str = stage
        self.message:       str = message
        self.recovery_hint: str = recovery_hint


class PreparationError(QuappError):
    """Raised when circuit_preparation_fn raises an exception."""


class TranspilationError(QuappError):
    """Raised when the circuit is incompatible with the target device topology."""


class ExecutionError(QuappError):
    """Raised on hardware timeout, device fault, or poll duration exceeded."""


class AnalysisError(QuappError):
    """Raised when result parsing or metadata extraction fails."""


class PostProcessingError(QuappError):
    """Raised when post_processing_fn raises an exception."""


class QuotaError(QuappError):
    """Raised when shot budget or API rate limit is exceeded."""


# ---------------------------------------------------------------------------
# Payload context  (mirrors main quapp's request-context pattern)
# ---------------------------------------------------------------------------
# In the main quapp, circuit_preparation_fn() receives no arguments —
# the payload is accessed via a request context object.  Here we replicate
# that pattern with a simple module-level variable that quapp_local.py sets
# before calling the handler function.

_payload_context: dict | None = None


def set_payload(payload: dict | None) -> None:
    """Set the active payload (called by quapp_local before invoking the handler)."""
    global _payload_context
    _payload_context = payload


def get_payload() -> dict | None:
    """
    Return the current invocation payload.

    Call this inside circuit_preparation_fn() to access the user-supplied
    JSON input without needing a function argument:

        from quapp_utils import get_payload

        def circuit_preparation_fn() -> QuantumCircuit:
            payload = get_payload()
            n = payload["n"]
            ...
    """
    return _payload_context


# ---------------------------------------------------------------------------
# ANALYSIS stage helpers
# ---------------------------------------------------------------------------

def extract_analysis(
    job_result,
    exec_elapsed_s: float,
    shots: int,
    *,
    backend=None,
    original_circuit=None,
    transpiled_circuit=None,
) -> dict:
    """
    Extract ANALYSIS-stage metrics from an Aer job result.

    Optional keyword arguments add reproducibility metadata (spec §4.2):
        backend            — Aer backend instance (for calibration_snapshot)
        original_circuit   — QuantumCircuit before transpile (for circuit_depth_before)
        transpiled_circuit — QuantumCircuit after transpile (for qubit_layout, depth_after, swap_count)

    When keyword args are omitted the function behaves identically to the old 3-arg signature.
    """
    import qiskit

    execution_time_ms = round(exec_elapsed_s * 1000)

    try:
        histogram  = job_result.get_counts()
        job_status = "DONE"
    except Exception:
        histogram  = {}
        job_status = "ERROR"

    # -- Reproducibility fields -----------------------------------------------
    calibration_snapshot = None
    if backend is not None:
        try:
            props = backend.properties()
            calibration_snapshot = props.to_dict() if props is not None else None
        except Exception:
            calibration_snapshot = None

    transpiler_version = f"qiskit=={qiskit.__version__}"

    qubit_layout = None
    circuit_depth_after = None
    swap_count = None
    if transpiled_circuit is not None:
        try:
            layout = transpiled_circuit.layout
            if layout is not None and hasattr(layout, "final_layout"):
                fl = layout.final_layout
                qubit_layout = list(fl) if fl is not None else None
        except Exception:
            qubit_layout = None
        circuit_depth_after = int(transpiled_circuit.depth())
        swap_count = int(transpiled_circuit.count_ops().get("swap", 0))

    circuit_depth_before = None
    if original_circuit is not None:
        circuit_depth_before = int(original_circuit.depth())

    return {
        "histogram":            histogram,
        "provider_job_id":      "local",
        "job_status":           job_status,
        "execution_time_ms":    execution_time_ms,
        "shots":                shots,
        "calibration_snapshot": calibration_snapshot,
        "transpiler_version":   transpiler_version,
        "qubit_layout":         qubit_layout,
        "circuit_depth_before": circuit_depth_before,
        "circuit_depth_after":  circuit_depth_after,
        "swap_count":           swap_count,
    }
