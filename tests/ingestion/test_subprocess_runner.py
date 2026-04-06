# tests/ingestion/test_subprocess_runner.py
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.ingestion.subprocess_runner import compile_and_run_cpp, compile_and_run_rust
from src.ingestion.models import (
    CompileError, EmptyOutputError, IngestionTimeoutError, SubprocessRuntimeError,
)


class TestCompileAndRunCpp(unittest.TestCase):
    def test_no_gpp_raises_compile_error(self):
        with patch("src.ingestion.subprocess_runner.shutil.which", return_value=None):
            with self.assertRaises(CompileError) as ctx:
                compile_and_run_cpp(Path("dummy.cpp"))
            self.assertIn("g++", str(ctx.exception))

    def test_compile_failure_raises_compile_error(self):
        mock_result = MagicMock()
        mock_result.returncode = 1
        mock_result.stderr = "error: expected ';'"
        with patch("src.ingestion.subprocess_runner.shutil.which", return_value="/usr/bin/g++"), \
             patch("src.ingestion.subprocess_runner.subprocess.run", return_value=mock_result):
            with self.assertRaises(CompileError) as ctx:
                compile_and_run_cpp(Path("dummy.cpp"))
            self.assertEqual(ctx.exception.stderr, "error: expected ';'")

    def test_run_failure_raises_subprocess_runtime_error(self):
        compile_ok = MagicMock()
        compile_ok.returncode = 0
        compile_ok.stderr = ""
        run_fail = MagicMock()
        run_fail.returncode = 1
        run_fail.stderr = "segfault"
        results = iter([compile_ok, run_fail])
        with patch("src.ingestion.subprocess_runner.shutil.which", return_value="/usr/bin/g++"), \
             patch("src.ingestion.subprocess_runner.subprocess.run", side_effect=lambda *a, **kw: next(results)):
            with self.assertRaises(SubprocessRuntimeError):
                compile_and_run_cpp(Path("dummy.cpp"))

    def test_empty_stdout_raises(self):
        compile_ok = MagicMock()
        compile_ok.returncode = 0
        run_empty = MagicMock()
        run_empty.returncode = 0
        run_empty.stdout = "   "
        results = iter([compile_ok, run_empty])
        with patch("src.ingestion.subprocess_runner.shutil.which", return_value="/usr/bin/g++"), \
             patch("src.ingestion.subprocess_runner.subprocess.run", side_effect=lambda *a, **kw: next(results)):
            with self.assertRaises(EmptyOutputError):
                compile_and_run_cpp(Path("dummy.cpp"))

    @unittest.skipUnless(shutil.which("g++") is not None, "g++ not available")
    def test_hello_world_cpp(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "hello.cpp"
            src.write_text('#include <iostream>\nint main(){std::cout<<"OPENQASM 3.0;\\n";}')
            result = compile_and_run_cpp(src)
            self.assertIn("OPENQASM", result)


class TestCompileAndRunRust(unittest.TestCase):
    def test_no_cargo_raises_compile_error(self):
        with patch("src.ingestion.subprocess_runner.shutil.which", return_value=None):
            with self.assertRaises(CompileError) as ctx:
                compile_and_run_rust(Path("src/main.rs"), Path("Cargo.toml"))
            self.assertIn("cargo", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
