# src/ingestion/subprocess_runner.py
from __future__ import annotations
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .models import (
    CompileError,
    EmptyOutputError,
    IngestionTimeoutError,
    SubprocessRuntimeError,
)

_CPP_COMPILE_TIMEOUT_S: int = 120
_CPP_RUN_TIMEOUT_S: int = 30
_RUST_BUILD_TIMEOUT_S: int = 300
_RUST_RUN_TIMEOUT_S: int = 30


def _is_cudaq(source: Path) -> bool:
    """Return True if *source* includes the CUDA-Q header."""
    try:
        text = source.read_text(encoding="utf-8", errors="ignore")
        return "#include <cudaq" in text or '#include "cudaq' in text
    except OSError:
        return False


def _cpp_compiler(source: Path) -> tuple[str, list[str]]:
    """Return (compiler_name, extra_flags) appropriate for *source*."""
    if _is_cudaq(source):
        nvqpp = shutil.which("nvq++")
        if nvqpp is None:
            raise CompileError(
                "nvq++ not found on PATH — install CUDA-Q to compile CUDA-Q handlers"
            )
        return nvqpp, []
    gpp = shutil.which("g++")
    if gpp is None:
        raise CompileError("g++ not found on PATH")
    return gpp, []


def compile_and_run_cpp(source: Path) -> str:
    """Compile *source* and run the binary. Returns stdout (QASM).

    Uses nvq++ for CUDA-Q files (#include <cudaq.h>), g++ otherwise.
    """
    compiler, extra_flags = _cpp_compiler(source)

    with tempfile.TemporaryDirectory() as tmpdir:
        binary = Path(tmpdir) / "cudaq_prog"
        try:
            compile_result = subprocess.run(
                [compiler, *extra_flags, str(source), "-o", str(binary)],
                capture_output=True,
                text=True,
                timeout=_CPP_COMPILE_TIMEOUT_S,
            )
        except subprocess.TimeoutExpired as exc:
            raise IngestionTimeoutError(
                f"{compiler} compilation timed out after {_CPP_COMPILE_TIMEOUT_S}s"
            ) from exc

        if compile_result.returncode != 0:
            raise CompileError(
                f"{compiler} returned {compile_result.returncode} for '{source}'",
                stderr=compile_result.stderr,
            )

        try:
            run_result = subprocess.run(
                [str(binary)],
                capture_output=True,
                text=True,
                timeout=_CPP_RUN_TIMEOUT_S,
            )
        except subprocess.TimeoutExpired as exc:
            raise IngestionTimeoutError(
                f"Compiled binary timed out after {_CPP_RUN_TIMEOUT_S}s"
            ) from exc

        if run_result.returncode != 0:
            raise SubprocessRuntimeError(
                f"Binary exited {run_result.returncode}",
                stderr=run_result.stderr,
            )

        stdout = run_result.stdout.strip()
        if not stdout:
            raise EmptyOutputError(
                f"Binary produced no stdout — expected QASM on stdout"
            )
        return stdout


def compile_and_run_rust(source: Path, cargo_toml: Path) -> str:
    """Build and run a Rust crate rooted at *cargo_toml*.  Returns stdout (QASM)."""
    cargo = shutil.which("cargo")
    if cargo is None:
        raise CompileError("cargo not found on PATH")

    cargo_toml = cargo_toml.resolve()
    crate_dir = cargo_toml.parent
    try:
        build_result = subprocess.run(
            [cargo, "build", "--release", "--manifest-path", str(cargo_toml)],
            capture_output=True,
            text=True,
            timeout=_RUST_BUILD_TIMEOUT_S,
            cwd=str(crate_dir),
        )
    except subprocess.TimeoutExpired as exc:
        raise IngestionTimeoutError(
            f"cargo build timed out after {_RUST_BUILD_TIMEOUT_S}s"
        ) from exc

    if build_result.returncode != 0:
        raise CompileError(
            f"cargo build failed for '{cargo_toml}'",
            stderr=build_result.stderr,
        )

    # Resolve binary name from Cargo.toml [[bin]] or package.name
    binary_name = _resolve_binary_name(cargo_toml, crate_dir)
    binary = crate_dir / "target" / "release" / binary_name

    if not binary.exists():
        raise CompileError(
            f"Expected release binary not found: '{binary}'",
            stderr=build_result.stderr,
        )

    try:
        run_result = subprocess.run(
            [str(binary)],
            capture_output=True,
            text=True,
            timeout=_RUST_RUN_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired as exc:
        raise IngestionTimeoutError(
            f"Rust binary timed out after {_RUST_RUN_TIMEOUT_S}s"
        ) from exc

    if run_result.returncode != 0:
        raise SubprocessRuntimeError(
            f"Rust binary exited {run_result.returncode}",
            stderr=run_result.stderr,
        )

    stdout = run_result.stdout.strip()
    if not stdout:
        raise EmptyOutputError("Rust binary produced no stdout — expected QASM on stdout")
    return stdout


def _resolve_binary_name(cargo_toml: Path, crate_dir: Path) -> str:
    """Parse Cargo.toml to find the release binary name."""
    text = cargo_toml.read_text(encoding="utf-8")
    # [[bin]] name = "foo"
    m = re.search(r'\[\[bin\]\].*?name\s*=\s*"([^"]+)"', text, re.DOTALL)
    if m:
        return m.group(1)
    # [package] name = "foo"
    m = re.search(r'\[package\].*?name\s*=\s*"([^"]+)"', text, re.DOTALL)
    if m:
        return m.group(1)
    # Fallback: use directory name
    return crate_dir.name
