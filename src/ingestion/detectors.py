# src/ingestion/detectors.py
from __future__ import annotations
import re
from pathlib import Path
from .models import UnsupportedFormatError


_EXT_MAP: dict[str, str] = {
    ".py": "python",
    ".cpp": "cuda_q",
    ".cu": "cuda_q",
    ".rs": "roqoqo",
    ".qasm": "qasm_auto",
}

_SUPPORTED_EXTS = ".py  .cpp  .cu  .rs  .qasm"
_SUPPORTED_SDKS = "Qiskit · CUDA-Q · roqoqo · OpenQASM 2/3"

_QASM_VERSION_RE = re.compile(r"OPENQASM\s+(\d+)", re.IGNORECASE)

_IMPORT_SIGNATURES: list[tuple[str, str]] = [
    ("qiskit", r"from\s+qiskit|import\s+qiskit"),
    ("cuda_q", r'#include\s+[<"]cudaq|import\s+cudaq'),
    ("roqoqo", r"use\s+roqoqo|extern\s+crate\s+roqoqo"),
]


def detect_language(source_path: Path) -> str:
    """Return a language identifier for *source_path*.

    Resolution order:
    1. Extension map (.py / .cpp / .cu / .rs / .qasm).
    2. For .py files, verify qiskit import is present; fall back to "python_generic".
    3. For .qasm files, inspect OPENQASM version line to distinguish qasm2 / qasm3.
    4. Import-scan fallback for ambiguous extensions.
    """
    ext = source_path.suffix.lower()
    if ext not in _EXT_MAP and ext not in (".qasm",):
        # Try import scan on unknown extensions
        return _import_scan(source_path)

    if ext == ".qasm":
        return _detect_qasm_version(source_path)

    lang = _EXT_MAP[ext]
    if lang == "python":
        text = source_path.read_text(encoding="utf-8", errors="replace")
        if re.search(r"from\s+qiskit|import\s+qiskit", text):
            return "qiskit"
        return "python_generic"
    return lang


def _detect_qasm_version(source_path: Path) -> str:
    text = source_path.read_text(encoding="utf-8", errors="replace")
    m = _QASM_VERSION_RE.search(text)
    if m:
        major = int(m.group(1))
        return "qasm3" if major >= 3 else "qasm2"
    raise UnsupportedFormatError(
        f"Cannot determine QASM version in '{source_path}': no OPENQASM header found. "
        f"Supported languages/SDKs: {_SUPPORTED_SDKS}"
    )


def _import_scan(source_path: Path) -> str:
    try:
        text = source_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise UnsupportedFormatError(f"Cannot read '{source_path}': {exc}") from exc
    for lang, pattern in _IMPORT_SIGNATURES:
        if re.search(pattern, text):
            return lang
    raise UnsupportedFormatError(
        f"Unsupported language or SDK in '{source_path}' "
        f"(extension: '{source_path.suffix or 'none'}'). "
        f"Supported extensions: {_SUPPORTED_EXTS}. "
        f"Supported SDKs: {_SUPPORTED_SDKS}"
    )
