# tests/ingestion/test_qiskit_to_qasm3.py
import unittest
from qiskit import QuantumCircuit
from src.ingestion.converters.qiskit_to_qasm3 import qiskit_to_qasm3


class TestQiskitToQasm3(unittest.TestCase):
    def test_bell_circuit(self):
        qc = QuantumCircuit(2)
        qc.h(0)
        qc.cx(0, 1)
        qc.measure_all()
        result = qiskit_to_qasm3(qc)
        self.assertIn("OPENQASM 3", result)

    def test_single_qubit(self):
        qc = QuantumCircuit(1)
        qc.x(0)
        result = qiskit_to_qasm3(qc)
        self.assertIsInstance(result, str)
        self.assertTrue(len(result) > 0)

    def test_returns_string(self):
        qc = QuantumCircuit(3)
        qc.h([0, 1, 2])
        result = qiskit_to_qasm3(qc)
        self.assertIsInstance(result, str)

    def test_empty_circuit(self):
        qc = QuantumCircuit(0)
        result = qiskit_to_qasm3(qc)
        self.assertIsInstance(result, str)


if __name__ == "__main__":
    unittest.main()
