# tests/test_tasks_ir.py
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from src.prefect_flow.tasks import setup_job, ingest_job, submit_job
from src.ingestion.models import NormalizedJobSpec, CircuitMetadata


class TestSetupJobIr(unittest.TestCase):
    def test_ir_payload_only_accepted(self):
        result = setup_job.fn(handler_path="", payload={}, ir_payload="OPENQASM 3.0;")
        self.assertEqual(result["ir_payload"], "OPENQASM 3.0;")

    def test_handler_path_only_accepted(self):
        import tempfile, os
        with tempfile.NamedTemporaryFile(suffix=".py", delete=False) as tmp:
            tmp.write(b"")
            path = tmp.name
        try:
            result = setup_job.fn(handler_path=path, payload={})
            self.assertEqual(result["handler_path"], path)
            self.assertIsNone(result["ir_payload"])
        finally:
            os.unlink(path)

    def test_neither_raises(self):
        with self.assertRaises(ValueError):
            setup_job.fn(handler_path="", payload={}, ir_payload=None)

    def test_non_dict_payload_raises(self):
        with self.assertRaises(TypeError):
            setup_job.fn(handler_path="", payload="bad", ir_payload="OPENQASM 3.0;")


class TestIngestJobTask(unittest.TestCase):
    def test_returns_job_def_with_ir_payload(self):
        fake_meta = CircuitMetadata(num_qubits=2, depth=3)
        fake_spec = NormalizedJobSpec(
            qasm3_str="OPENQASM 3.0;\nqubit[2] q;",
            metadata=fake_meta,
            payload={"theta": 0.5},
            shots=256,
            source_language="qiskit",
        )
        with patch("src.ingestion.pipeline.ingest", return_value=fake_spec):
            result = ingest_job.fn("/path/handler.py", {"theta": 0.5}, shots=256)
        self.assertEqual(result["ir_payload"], "OPENQASM 3.0;\nqubit[2] q;")
        self.assertEqual(result["shots"], 256)
        self.assertEqual(result["handler_path"], "")

    def test_cargo_toml_forwarded(self):
        fake_meta = CircuitMetadata(num_qubits=1, depth=1)
        fake_spec = NormalizedJobSpec(
            qasm3_str="OPENQASM 3.0;",
            metadata=fake_meta,
            payload={},
            shots=100,
            source_language="roqoqo",
        )
        captured = {}
        def mock_ingest(source_path, payload, shots, cargo_toml):
            captured["cargo_toml"] = cargo_toml
            return fake_spec
        with patch("src.ingestion.pipeline.ingest", side_effect=mock_ingest):
            ingest_job.fn("/crate/main.rs", {}, shots=100, cargo_toml="/crate/Cargo.toml")
        from pathlib import Path
        self.assertEqual(captured["cargo_toml"], Path("/crate/Cargo.toml"))


class TestSubmitJobIrForwarding(unittest.IsolatedAsyncioTestCase):
    async def test_ir_payload_forwarded_to_client(self):
        mock_client = AsyncMock()
        mock_client.submit_job = AsyncMock(return_value=42)
        job_def = {
            "handler_path": "",
            "payload": {},
            "device": "aer_simulator",
            "shots": 128,
            "ir_payload": "OPENQASM 3.0;",
        }
        result = await submit_job.fn(job_def, client=mock_client)
        self.assertEqual(result, 42)
        mock_client.submit_job.assert_called_once_with(
            handler_path="",
            payload={},
            device="aer_simulator",
            shots=128,
            ir_payload="OPENQASM 3.0;",
            cargo_toml=None,
        )

    async def test_no_ir_payload_forwards_none(self):
        mock_client = AsyncMock()
        mock_client.submit_job = AsyncMock(return_value=7)
        job_def = {"handler_path": "h.py", "payload": {}, "device": "aer_simulator", "shots": 1024}
        await submit_job.fn(job_def, client=mock_client)
        _, kwargs = mock_client.submit_job.call_args
        self.assertIsNone(kwargs.get("ir_payload"))


if __name__ == "__main__":
    unittest.main()
