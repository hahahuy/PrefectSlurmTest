# tests/ingestion/test_metadata.py
import unittest
from qiskit import QuantumCircuit, qasm3
from src.ingestion.metadata import extract_metadata
from src.ingestion.models import CircuitMetadata


def _bell_qasm3() -> str:
    qc = QuantumCircuit(2)
    qc.h(0)
    qc.cx(0, 1)
    qc.measure_all()
    return qasm3.dumps(qc)


class TestExtractMetadata(unittest.TestCase):
    def test_returns_circuit_metadata(self):
        result = extract_metadata(_bell_qasm3())
        self.assertIsInstance(result, CircuitMetadata)

    def test_num_qubits_correct(self):
        result = extract_metadata(_bell_qasm3())
        self.assertEqual(result.num_qubits, 2)

    def test_depth_positive(self):
        result = extract_metadata(_bell_qasm3())
        self.assertGreater(result.depth, 0)

    def test_gate_counts_is_dict(self):
        result = extract_metadata(_bell_qasm3())
        self.assertIsInstance(result.gate_counts, dict)
        self.assertTrue(len(result.gate_counts) > 0)

    def test_single_qubit_circuit(self):
        qc = QuantumCircuit(1)
        qc.x(0)
        result = extract_metadata(qasm3.dumps(qc))
        self.assertEqual(result.num_qubits, 1)

    def test_invalid_qasm3_raises(self):
        with self.assertRaises(Exception):
            extract_metadata("this is not valid qasm3")


if __name__ == "__main__":
    unittest.main()
