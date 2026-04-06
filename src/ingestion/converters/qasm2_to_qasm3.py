# src/ingestion/converters/qasm2_to_qasm3.py
from __future__ import annotations
from qiskit import qasm2, qasm3  # type: ignore


def qasm2_to_qasm3(qasm2_str: str) -> str:
    """Convert an OpenQASM 2.0 string to OpenQASM 3 via Qiskit round-trip."""
    qc = qasm2.loads(qasm2_str)
    return qasm3.dumps(qc)
