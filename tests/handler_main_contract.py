from qiskit import QuantumCircuit
from quapp_utils import get_payload

def circuit_preparation_fn() -> QuantumCircuit:
    payload = get_payload()
    n = int(payload.get("n", 1))
    qc = QuantumCircuit(n, n)
    for i in range(n):
        qc.h(i)
    qc.measure_all()
    return qc

def post_processing_fn(result) -> dict:
    return {"counts": result.get_counts()}
