# tests/ingestion/test_pipeline.py
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.ingestion.models import (
    CircuitMetadata, MissingManifestError, NormalizedJobSpec, UnsupportedFormatError,
)
from src.ingestion.pipeline import ingest


def _make_qasm3_file(tmp_dir: str) -> Path:
    from qiskit import QuantumCircuit, qasm3
    qc = QuantumCircuit(2)
    qc.h(0)
    qc.cx(0, 1)
    qc.measure_all()
    p = Path(tmp_dir) / "bell.qasm"
    p.write_text(qasm3.dumps(qc), encoding="utf-8")
    return p


class TestIngest(unittest.TestCase):
    def test_qasm3_file_returns_normalized_spec(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = _make_qasm3_file(tmp)
            spec = ingest(p, payload={"theta": 0.1}, shots=256)
            self.assertIsInstance(spec, NormalizedJobSpec)
            self.assertEqual(spec.shots, 256)
            self.assertEqual(spec.payload["theta"], 0.1)
            self.assertEqual(spec.source_language, "qasm3")

    def test_qasm3_metadata_populated(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = _make_qasm3_file(tmp)
            spec = ingest(p, payload={}, shots=512)
            self.assertIsInstance(spec.metadata, CircuitMetadata)
            self.assertEqual(spec.metadata.num_qubits, 2)
            self.assertGreater(spec.metadata.depth, 0)

    def test_roqoqo_missing_cargo_toml_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "main.rs"
            src.write_text("use roqoqo::Circuit;\n", encoding="utf-8")
            with self.assertRaises(MissingManifestError):
                ingest(src, payload={}, shots=100, cargo_toml=None)

    def test_unsupported_file_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "circuit.xyz"
            src.write_text("random stuff", encoding="utf-8")
            with self.assertRaises(UnsupportedFormatError):
                ingest(src, payload={}, shots=100)

    def test_qasm2_file_converts_to_qasm3(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "circuit.qasm"
            src.write_text(
                'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[1];\nh q[0];\n',
                encoding="utf-8",
            )
            spec = ingest(src, payload={}, shots=128)
            self.assertEqual(spec.source_language, "qasm2")
            self.assertIn("OPENQASM 3", spec.qasm3_str)

    def test_cuda_q_delegates_and_returns_spec(self):
        fake_qasm3 = "OPENQASM 3.0;\nqubit[1] q;\nh q[0];"
        fake_meta = CircuitMetadata(num_qubits=1, depth=1, gate_counts={"h": 1})
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "prog.cpp"
            src.write_text("#include <cudaq>", encoding="utf-8")
            with patch("src.ingestion.pipeline.cuda_q_to_qasm3", return_value=fake_qasm3), \
                 patch("src.ingestion.pipeline.extract_metadata", return_value=fake_meta):
                spec = ingest(src, payload={}, shots=64)
        self.assertEqual(spec.source_language, "cuda_q")
        self.assertEqual(spec.qasm3_str, fake_qasm3)

    def test_qiskit_py_file_returns_spec(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "handler.py"
            src.write_text(
                "from qiskit import QuantumCircuit\n"
                "def circuit_preparation_fn():\n"
                "    qc = QuantumCircuit(1)\n"
                "    qc.h(0)\n"
                "    return qc\n",
                encoding="utf-8",
            )
            spec = ingest(src, payload={}, shots=100)
        self.assertEqual(spec.source_language, "qiskit")
        self.assertIn("OPENQASM 3", spec.qasm3_str)


if __name__ == "__main__":
    unittest.main()
