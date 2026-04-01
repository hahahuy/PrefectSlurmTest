from qiskit import QuantumCircuit
from quapp_utils import HandlerContext


def circuit_preparation_fn(ctx: HandlerContext) -> QuantumCircuit:
    payload = ctx.input
    n = int(payload.get("n", 1))
    qc = QuantumCircuit(n, n)
    for i in range(n):
        qc.h(i)
    qc.measure_all()
    return qc


def post_processing_fn(result) -> dict:
    return {"counts": result.raw.get_counts()}
