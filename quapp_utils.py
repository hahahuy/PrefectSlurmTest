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

def extract_analysis(job_result, exec_elapsed_s: float, shots: int) -> dict:
    """
    Extract ANALYSIS-stage metrics from an Aer job result.

    Mirrors what the main quapp does in device.py ANALYSIS stage:
      - histogram_data    = _produce_histogram_data(job_result)
      - provider_job_id   = _get_provider_job_id(job)
      - job_status        = _get_job_status(job)
      - execution_time    = _calculate_execution_time(job_result)   (ms)
      - shots             = _get_shots(job_result)

    Returns a dict with keys:
        histogram         – raw counts dict (may be empty on error)
        provider_job_id   – "local" (Aer has no vendor job ID)
        job_status        – "DONE" or "ERROR"
        execution_time_ms – int, milliseconds
        shots             – int
    """
    execution_time_ms = round(exec_elapsed_s * 1000)

    try:
        histogram = job_result.get_counts()
        job_status = "DONE"
    except Exception:
        histogram = {}
        job_status = "ERROR"

    return {
        "histogram": histogram,
        "provider_job_id": "local",
        "job_status": job_status,
        "execution_time_ms": execution_time_ms,
        "shots": shots,
    }
