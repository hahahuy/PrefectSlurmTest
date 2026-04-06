from __future__ import annotations
import re
from pathlib import Path
from ..models import MissingManifestError, UnsupportedFormatError
from ..subprocess_runner import compile_and_run_rust


ROQOQO_SUPPORTED_GATES = {
    "h", "x", "y", "z", "s", "t", "sdg", "tdg",
    "cx", "cz", "cy", "swap", "ccx",
    "rx", "ry", "rz", "u1", "u2", "u3",
    "measure", "barrier", "reset",
}


def _validate_qasm2_gates(qasm2_str: str) -> None:
    """Raise UnsupportedFormatError if QASM2 output contains non-roqoqo gates.

    roqoqo silently drops custom gates during QASM2 export — this check
    catches truncated output before it poisons downstream execution.
    """
    # Gate calls look like: `name` `args`; or `name`(`params`) `args`;
    gate_pattern = re.compile(r"^\s*([a-z][a-z0-9_]*)\s*[\(;\s]", re.MULTILINE | re.IGNORECASE)
    found = {m.group(1).lower() for m in gate_pattern.finditer(qasm2_str)}
    # Remove known QASM 2 keywords that are not gate names
    keywords = {"openqasm", "include", "qreg", "creg", "gate", "if", "barrier", "measure", "reset"}
    gate_names = found - keywords
    unsupported = gate_names - ROQOQO_SUPPORTED_GATES
    if unsupported:
        raise UnsupportedFormatError(
            f"roqoqo QASM2 output contains unsupported/dropped gates: {sorted(unsupported)}. "
            "These were likely silently dropped by roqoqo's QASM exporter."
        )


def roqoqo_to_qasm2(args: tuple[Path, Path]) -> str:
    """Build the roqoqo Rust crate and capture its QASM 2 stdout.

    *args* is a (source_path, cargo_toml) tuple so the converter signature
    is compatible with ConversionGraph edges (single payload argument).

    The Rust program must use roqoqo_qasm to serialise a Circuit and
    print valid OPENQASM 2.0 to stdout.

    Raises UnsupportedFormatError if output contains gates roqoqo silently
    dropped during export (gate whitelist check per spec risk mitigation).
    """
    source_path, cargo_toml = args
    if cargo_toml is None:
        raise MissingManifestError(
            "Cargo.toml path is required for roqoqo Rust sources"
        )
    qasm2_str = compile_and_run_rust(source_path, cargo_toml)
    _validate_qasm2_gates(qasm2_str)
    return qasm2_str
