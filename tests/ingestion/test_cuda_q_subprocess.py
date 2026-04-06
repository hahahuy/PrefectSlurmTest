# tests/ingestion/test_cuda_q_subprocess.py
import unittest
from pathlib import Path
from unittest.mock import patch

from src.ingestion.converters.cuda_q_subprocess import cuda_q_to_qasm3
from src.ingestion.models import CompileError


class TestCudaQToQasm3(unittest.TestCase):
    def test_delegates_to_compile_and_run_cpp(self):
        """cuda_q_to_qasm3 must call compile_and_run_cpp with the same path."""
        captured = {}

        def mock_compile(source):
            captured["source"] = source
            return "OPENQASM 3.0;\nqubit[1] q;\nh q[0];"

        with patch(
            "src.ingestion.converters.cuda_q_subprocess.compile_and_run_cpp",
            side_effect=mock_compile,
        ):
            result = cuda_q_to_qasm3(Path("/fake/program.cpp"))

        self.assertEqual(captured["source"], Path("/fake/program.cpp"))
        self.assertIn("OPENQASM", result)

    def test_propagates_compile_error(self):
        with patch(
            "src.ingestion.converters.cuda_q_subprocess.compile_and_run_cpp",
            side_effect=CompileError("compile failed", stderr="err"),
        ):
            with self.assertRaises(CompileError):
                cuda_q_to_qasm3(Path("/fake/bad.cpp"))

    def test_return_type_is_str(self):
        with patch(
            "src.ingestion.converters.cuda_q_subprocess.compile_and_run_cpp",
            return_value="OPENQASM 3.0;",
        ):
            result = cuda_q_to_qasm3(Path("/fake/ok.cpp"))
            self.assertIsInstance(result, str)


if __name__ == "__main__":
    unittest.main()
