# tests/ingestion/test_qasm2_to_qasm3.py
import unittest
from src.ingestion.converters.qasm2_to_qasm3 import qasm2_to_qasm3

_BELL_QASM2 = """OPENQASM 2.0;
include "qelib1.inc";
qreg q[2];
creg c[2];
h q[0];
cx q[0],q[1];
measure q[0] -> c[0];
measure q[1] -> c[1];
"""


class TestQasm2ToQasm3(unittest.TestCase):
    def test_bell_roundtrip(self):
        result = qasm2_to_qasm3(_BELL_QASM2)
        self.assertIn("OPENQASM 3", result)

    def test_returns_string(self):
        result = qasm2_to_qasm3(_BELL_QASM2)
        self.assertIsInstance(result, str)

    def test_single_gate(self):
        src = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[1];\nh q[0];\n'
        result = qasm2_to_qasm3(src)
        self.assertIn("OPENQASM 3", result)

    def test_invalid_qasm2_raises(self):
        with self.assertRaises(Exception):
            qasm2_to_qasm3("this is not valid qasm")


if __name__ == "__main__":
    unittest.main()
