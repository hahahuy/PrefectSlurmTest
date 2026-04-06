from qiskit import QuantumCircuit
from qiskit.circuit.library import QFT


def circuit_preparation_fn() -> QuantumCircuit:
    """4-qubit Quantum Fourier Transform."""
    qc = QuantumCircuit(4)
    qc.x([0, 2])  # input state |0101>
    qc.compose(QFT(4, do_swaps=True), inplace=True)
    qc.measure_all()
    return qc


def post_processing_fn(result) -> dict:
    counts = result.get_counts()
    total = sum(counts.values())
    top = sorted(counts.items(), key=lambda x: -x[1])[:5]
    return {
        "top_states": {s: round(c / total, 4) for s, c in top},
        "num_unique_states": len(counts),
    }
