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


# =============================================================================
# BackendAdapter plugin interface + BackendRegistry (spec §4.2)
# =============================================================================
from abc import ABC, abstractmethod


class BackendAdapter(ABC):
    """Abstract base for backend provider adapters."""

    @abstractmethod
    def create_backend(self):
        """Instantiate and return the backend object."""
        ...

    @abstractmethod
    def backend_name(self) -> str:
        """Human-readable name for this backend."""
        ...


class BackendRegistry:
    """Plugin registry mapping provider tag strings → BackendAdapter subclasses."""
    _registry: dict[str, type[BackendAdapter]] = {}

    @classmethod
    def register(cls, tag: str, adapter_cls: type[BackendAdapter]) -> None:
        cls._registry[tag] = adapter_cls

    @classmethod
    def get(cls, tag: str) -> BackendAdapter:
        if tag not in cls._registry:
            raise ValueError(f"No adapter registered for provider tag: {tag!r}")
        return cls._registry[tag]()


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


# =============================================================================
# Default Aer adapter registrations (local simulator backends)
# =============================================================================

def _register_aer_defaults():
    """Register built-in Aer backends so quapp_local can use BackendRegistry."""
    try:
        from qiskit_aer import AerSimulator
        from qiskit_aer.backends import QasmSimulator, StatevectorSimulator

        def _make_aer_adapter(name, factory_fn):
            class _AerAdapter(BackendAdapter):
                def create_backend(self):
                    return factory_fn()
                def backend_name(self) -> str:
                    return name
            _AerAdapter.__name__ = f"AerAdapter_{name}"
            return _AerAdapter

        _aer_backends = {
            "aer_simulator":                      lambda: AerSimulator(),
            "aer_simulator_statevector":           lambda: AerSimulator(method='statevector'),
            "qasm_simulator":                      lambda: QasmSimulator(),
            "aer_simulator_unitary":               lambda: AerSimulator(method='unitary'),
            "aer_simulator_density_matrix":        lambda: AerSimulator(method='density_matrix'),
            "statevector_simulator":               lambda: StatevectorSimulator(),
            "aer_simulator_stabilizer":            lambda: AerSimulator(method='stabilizer'),
            "aer_simulator_matrix_product_state":  lambda: AerSimulator(method='matrix_product_state'),
            "aer_simulator_extended_stabilizer":   lambda: AerSimulator(method='extended_stabilizer'),
            "aer_simulator_superop":               lambda: AerSimulator(method='superop'),
        }
        for tag, factory_fn in _aer_backends.items():
            BackendRegistry.register(tag, _make_aer_adapter(tag, factory_fn))
    except ImportError:
        pass  # Aer not installed; adapters unavailable


_register_aer_defaults()


# =============================================================================
# PollStrategy interface (spec §4.2)
# =============================================================================
import time as _time
from typing import Callable


class PollStrategy(ABC):
    """Abstract polling strategy for async backend providers."""

    @abstractmethod
    def poll(
        self,
        handle,
        fetch_status: Callable,
        on_heartbeat: Callable[[], None],
    ) -> str:
        """
        Poll until the job reaches a terminal state ('DONE' or 'FAILED').
        Raises ExecutionError if max_duration is exceeded.
        """
        ...


class FixedIntervalPoller(PollStrategy):
    """Backward-compatible fixed-interval polling loop."""
    _TERMINAL = frozenset({"DONE", "COMPLETED", "FAILED", "ERROR", "CANCELLED"})

    def __init__(self, interval: float = 5.0, max_duration: float = 3600.0):
        self.interval     = interval
        self.max_duration = max_duration

    def poll(self, handle, fetch_status: Callable, on_heartbeat: Callable[[], None]) -> str:
        deadline = _time.monotonic() + self.max_duration
        while True:
            status = fetch_status(handle)
            if status in self._TERMINAL:
                return status
            if _time.monotonic() >= deadline:
                raise ExecutionError(
                    stage="execution",
                    message=f"Job timed out after {self.max_duration}s during polling.",
                    recovery_hint="Retry or increase max_poll_duration.",
                )
            on_heartbeat()
            _time.sleep(self.interval)


class ExponentialBackoffPoller(PollStrategy):
    """
    Adaptive polling with exponential backoff and configurable cap.
    Scaffolded for IBM Cloud and RIKEN async providers (future use).
    """
    _TERMINAL = frozenset({"DONE", "COMPLETED", "FAILED", "ERROR", "CANCELLED"})

    def __init__(
        self,
        initial_interval: float = 5.0,
        max_interval:     float = 60.0,
        max_duration:     float = 3600.0,
        backoff_factor:   float = 1.5,
        heartbeat_every:  float = 30.0,
    ):
        self.initial_interval = initial_interval
        self.max_interval     = max_interval
        self.max_duration     = max_duration
        self.backoff_factor   = backoff_factor
        self.heartbeat_every  = heartbeat_every

    def poll(self, handle, fetch_status: Callable, on_heartbeat: Callable[[], None]) -> str:
        deadline       = _time.monotonic() + self.max_duration
        interval       = self.initial_interval
        last_heartbeat = _time.monotonic()
        while True:
            status = fetch_status(handle)
            if status in self._TERMINAL:
                return status
            now = _time.monotonic()
            if now >= deadline:
                raise ExecutionError(
                    stage="execution",
                    message=f"Job timed out after {self.max_duration}s during polling.",
                    recovery_hint="Retry or increase max_poll_duration.",
                )
            if now - last_heartbeat >= self.heartbeat_every:
                on_heartbeat()
                last_heartbeat = now
            _time.sleep(min(interval, max(0.0, deadline - now)))
            interval = min(interval * self.backoff_factor, self.max_interval)
