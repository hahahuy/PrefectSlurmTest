from qiskit import QuantumCircuit
from qiskit.circuit.library import GroverOperator, PhaseOracle


def circuit_preparation_fn() -> QuantumCircuit:
    """Grover search for |11> in 2-qubit space (1 iteration)."""
    oracle = PhaseOracle("x & y")  # marks |11>
    grover_op = GroverOperator(oracle)
    qc = QuantumCircuit(2)
    qc.h([0, 1])
    qc.compose(grover_op, inplace=True)
    qc.measure_all()
    return qc


def post_processing_fn(result) -> dict:
    counts = result.get_counts()
    total = sum(counts.values())
    winner = max(counts, key=counts.get)
    return {
        "counts": counts,
        "winner_state": winner,
        "winner_probability": round(counts[winner] / total, 4),
    }
