# src/ingestion/metadata.py
from __future__ import annotations
from qiskit import qasm3, transpile  # type: ignore
from qiskit_aer import AerSimulator  # type: ignore
from .models import CircuitMetadata


def extract_metadata(qasm3_str: str) -> CircuitMetadata:
    """Parse a QASM 3 string and return circuit metadata.

    Uses qiskit.qasm3.loads() to parse, then transpile() against AerSimulator
    to get a hardware-mapped depth and gate counts.
    """
    qc = qasm3.loads(qasm3_str)
    backend = AerSimulator()
    tqc = transpile(qc, backend=backend, optimization_level=0)
    gate_counts: dict[str, int] = dict(tqc.count_ops())
    return CircuitMetadata(
        num_qubits=tqc.num_qubits,
        depth=tqc.depth(),
        gate_counts=gate_counts,
    )
