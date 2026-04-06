# tests/ingestion/test_detectors.py
import tempfile
import unittest
from pathlib import Path
from src.ingestion.detectors import detect_language
from src.ingestion.models import UnsupportedFormatError


def _write(suffix: str, content: str) -> Path:
    f = tempfile.NamedTemporaryFile(suffix=suffix, mode="w", delete=False, encoding="utf-8")
    f.write(content)
    f.close()
    return Path(f.name)


class TestDetectLanguage(unittest.TestCase):
    def test_qiskit_py(self):
        p = _write(".py", "from qiskit import QuantumCircuit\n")
        self.assertEqual(detect_language(p), "qiskit")

    def test_generic_py(self):
        p = _write(".py", "import numpy as np\n")
        self.assertEqual(detect_language(p), "python_generic")

    def test_cpp_is_cuda_q(self):
        p = _write(".cpp", '#include <cudaq>\nint main() {}')
        self.assertEqual(detect_language(p), "cuda_q")

    def test_cu_is_cuda_q(self):
        p = _write(".cu", '#include <cudaq>\n')
        self.assertEqual(detect_language(p), "cuda_q")

    def test_rs_is_roqoqo(self):
        p = _write(".rs", "use roqoqo::Circuit;\n")
        self.assertEqual(detect_language(p), "roqoqo")

    def test_qasm2_file(self):
        p = _write(".qasm", 'OPENQASM 2.0;\ninclude "qelib1.inc";\n')
        self.assertEqual(detect_language(p), "qasm2")

    def test_qasm3_file(self):
        p = _write(".qasm", "OPENQASM 3.0;\nqubit[2] q;\n")
        self.assertEqual(detect_language(p), "qasm3")

    def test_qasm_no_header_raises(self):
        p = _write(".qasm", "// no header\n")
        with self.assertRaises(UnsupportedFormatError):
            detect_language(p)

    def test_unknown_ext_with_qiskit_import(self):
        p = _write(".txt", "import qiskit\n")
        self.assertEqual(detect_language(p), "qiskit")

    def test_unknown_ext_no_signature_raises(self):
        p = _write(".xyz", "hello world\n")
        with self.assertRaises(UnsupportedFormatError):
            detect_language(p)


if __name__ == "__main__":
    unittest.main()
