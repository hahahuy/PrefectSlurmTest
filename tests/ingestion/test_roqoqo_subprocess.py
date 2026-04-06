import unittest
from pathlib import Path
from unittest.mock import patch

from src.ingestion.converters.roqoqo_subprocess import roqoqo_to_qasm2, _validate_qasm2_gates
from src.ingestion.models import MissingManifestError, CompileError, UnsupportedFormatError


class TestRoqoqoToQasm2(unittest.TestCase):
    def test_none_cargo_toml_raises(self):
        with self.assertRaises(MissingManifestError):
            roqoqo_to_qasm2((Path("src/main.rs"), None))

    def test_delegates_to_compile_and_run_rust(self):
        captured = {}

        def mock_run(source, cargo_toml):
            captured["source"] = source
            captured["cargo_toml"] = cargo_toml
            return "OPENQASM 2.0;\nqreg q[1];\nh q[0];"

        with patch(
            "src.ingestion.converters.roqoqo_subprocess.compile_and_run_rust",
            side_effect=mock_run,
        ):
            result = roqoqo_to_qasm2((Path("/crate/src/main.rs"), Path("/crate/Cargo.toml")))

        self.assertEqual(captured["source"], Path("/crate/src/main.rs"))
        self.assertEqual(captured["cargo_toml"], Path("/crate/Cargo.toml"))
        self.assertIn("OPENQASM", result)

    def test_propagates_compile_error(self):
        with patch(
            "src.ingestion.converters.roqoqo_subprocess.compile_and_run_rust",
            side_effect=CompileError("build failed", stderr="error[E0404]"),
        ):
            with self.assertRaises(CompileError):
                roqoqo_to_qasm2((Path("main.rs"), Path("Cargo.toml")))

    def test_returns_string(self):
        with patch(
            "src.ingestion.converters.roqoqo_subprocess.compile_and_run_rust",
            return_value="OPENQASM 2.0;\nqreg q[1];\nh q[0];",
        ):
            result = roqoqo_to_qasm2((Path("main.rs"), Path("Cargo.toml")))
            self.assertIsInstance(result, str)


class TestValidateQasm2Gates(unittest.TestCase):
    def test_valid_gates_no_error(self):
        qasm = "OPENQASM 2.0;\nqreg q[2];\nh q[0];\ncx q[0],q[1];"
        # Should not raise
        _validate_qasm2_gates(qasm)

    def test_unsupported_gate_raises(self):
        qasm = "OPENQASM 2.0;\nqreg q[1];\nmycustomgate q[0];"
        with self.assertRaises(UnsupportedFormatError) as ctx:
            _validate_qasm2_gates(qasm)
        self.assertIn("mycustomgate", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
