# src/ingestion/converters/qiskit_to_qasm3.py
from __future__ import annotations
from qiskit import QuantumCircuit  # type: ignore
from qiskit import qasm3  # type: ignore


def qiskit_to_qasm3(qc: QuantumCircuit) -> str:
    """Serialise a Qiskit QuantumCircuit to an OpenQASM 3 string."""
    return qasm3.dumps(qc)
