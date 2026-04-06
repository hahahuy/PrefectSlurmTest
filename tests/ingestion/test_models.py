# tests/ingestion/test_models.py
import unittest
from src.ingestion.models import (
    CircuitMetadata, NormalizedJobSpec, IngestionError,
    UnsupportedFormatError, CompileError, IngestionTimeoutError,
    SubprocessRuntimeError, EmptyOutputError, MissingManifestError,
)


class TestCircuitMetadata(unittest.TestCase):
    def test_defaults(self):
        m = CircuitMetadata(num_qubits=2, depth=5)
        self.assertEqual(m.num_qubits, 2)
        self.assertEqual(m.depth, 5)
        self.assertEqual(m.gate_counts, {})

    def test_gate_counts(self):
        m = CircuitMetadata(num_qubits=1, depth=1, gate_counts={"h": 1})
        self.assertEqual(m.gate_counts["h"], 1)


class TestNormalizedJobSpec(unittest.TestCase):
    def test_fields(self):
        meta = CircuitMetadata(num_qubits=3, depth=4)
        spec = NormalizedJobSpec(
            qasm3_str="OPENQASM 3.0;",
            metadata=meta,
            payload={"theta": 0.5},
            shots=512,
            source_language="qiskit",
        )
        self.assertEqual(spec.qasm3_str, "OPENQASM 3.0;")
        self.assertEqual(spec.shots, 512)
        self.assertEqual(spec.source_language, "qiskit")
        self.assertEqual(spec.payload["theta"], 0.5)


class TestErrorHierarchy(unittest.TestCase):
    def test_all_are_ingestion_error(self):
        for cls in (UnsupportedFormatError, CompileError, IngestionTimeoutError,
                    SubprocessRuntimeError, EmptyOutputError, MissingManifestError):
            with self.subTest(cls=cls.__name__):
                self.assertTrue(issubclass(cls, IngestionError))

    def test_compile_error_has_stderr(self):
        e = CompileError("failed", stderr="error: undefined symbol")
        self.assertEqual(e.stderr, "error: undefined symbol")
        self.assertIn("failed", str(e))

    def test_subprocess_runtime_error_has_stderr(self):
        e = SubprocessRuntimeError("crash", stderr="segfault")
        self.assertEqual(e.stderr, "segfault")


if __name__ == "__main__":
    unittest.main()
