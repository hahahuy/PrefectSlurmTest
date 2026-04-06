# tests/test_models_ir.py
import unittest
from src.mock_slurm.models import JobSubmit, JobRecord
from datetime import datetime, timezone
from pydantic import ValidationError


class TestJobSubmitIr(unittest.TestCase):
    def test_handler_path_only(self):
        j = JobSubmit(handler_path="/path/to/handler.py", payload={})
        self.assertEqual(j.handler_path, "/path/to/handler.py")
        self.assertIsNone(j.ir_payload)

    def test_ir_payload_only(self):
        j = JobSubmit(handler_path="", payload={}, ir_payload="OPENQASM 3.0;")
        self.assertEqual(j.ir_payload, "OPENQASM 3.0;")
        self.assertEqual(j.handler_path, "")

    def test_both_set(self):
        j = JobSubmit(handler_path="h.py", payload={}, ir_payload="OPENQASM 3.0;")
        self.assertIsNotNone(j.ir_payload)
        self.assertEqual(j.handler_path, "h.py")

    def test_neither_raises(self):
        with self.assertRaises(ValidationError):
            JobSubmit(handler_path="", payload={}, ir_payload=None)

    def test_backward_compatible_handler_path(self):
        # Old clients that only pass handler_path still work
        j = JobSubmit(handler_path="/handlers/bell.py", payload={"x": 1})
        self.assertIsNone(j.ir_payload)


class TestJobRecordIr(unittest.TestCase):
    def _record(self, **kwargs):
        defaults = dict(
            job_id=1,
            handler_path="",
            payload={},
            device="aer_simulator",
            shots=1024,
            submitted_at=datetime.now(timezone.utc),
        )
        defaults.update(kwargs)
        return JobRecord(**defaults)

    def test_ir_payload_none_by_default(self):
        r = self._record(handler_path="h.py")
        self.assertIsNone(r.ir_payload)

    def test_ir_payload_round_trip(self):
        qasm = "OPENQASM 3.0;\nqubit[1] q;\n"
        r = self._record(ir_payload=qasm)
        self.assertEqual(r.ir_payload, qasm)

    def test_model_serialises_ir_payload(self):
        qasm = "OPENQASM 3.0;"
        r = self._record(ir_payload=qasm)
        d = r.model_dump()
        self.assertEqual(d["ir_payload"], qasm)


if __name__ == "__main__":
    unittest.main()
