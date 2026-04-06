# src/ingestion/converters/cuda_q_subprocess.py
from __future__ import annotations
from pathlib import Path
from ..subprocess_runner import compile_and_run_cpp


def cuda_q_to_qasm3(source_path: Path) -> str:
    """Compile a CUDA-Q C++ source file and capture its QASM 3 stdout.

    The C++ program is expected to call cudaq::to_qir() or equivalent
    and print OPENQASM 3 to stdout.
    """
    return compile_and_run_cpp(source_path)
