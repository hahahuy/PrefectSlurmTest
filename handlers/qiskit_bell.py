from qiskit import QuantumCircuit


def circuit_preparation_fn() -> QuantumCircuit:
    qc = QuantumCircuit(2)
    qc.h(0)
    qc.cx(0, 1)
    qc.measure_all()
    return qc


def post_processing_fn(result) -> dict:
    counts = result.get_counts()
    total = sum(counts.values())
    return {
        "counts": counts,
        "probabilities": {s: round(c / total, 4) for s, c in counts.items()},
    }
