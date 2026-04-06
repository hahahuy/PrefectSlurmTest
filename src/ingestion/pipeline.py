# src/ingestion/pipeline.py
from __future__ import annotations
from pathlib import Path
from typing import Optional

from .converters.cuda_q_subprocess import cuda_q_to_qasm3
from .converters.qasm2_to_qasm3 import qasm2_to_qasm3
from .converters.qiskit_to_qasm3 import qiskit_to_qasm3
from .converters.roqoqo_subprocess import roqoqo_to_qasm2
from .detectors import detect_language
from .graph import ConversionGraph
from .metadata import extract_metadata
from .models import NormalizedJobSpec, UnsupportedFormatError

# ---------------------------------------------------------------------------
# Build the global conversion graph once at import time
# ---------------------------------------------------------------------------
_GRAPH = ConversionGraph()

_GRAPH.register_node("qasm3")
_GRAPH.register_node("qasm2")
_GRAPH.register_node("qiskit")
_GRAPH.register_node("cuda_q")
_GRAPH.register_node("roqoqo")

# qiskit  ->  qasm3  (direct)
_GRAPH.register_edge("qiskit", "qasm3", lambda src: _qiskit_file_to_qasm3(src))

# qasm2  ->  qasm3
_GRAPH.register_edge("qasm2", "qasm3", lambda src: qasm2_to_qasm3(Path(src).read_text(encoding="utf-8")))

# qasm3 is already the target (identity not needed — we detect qasm3 directly)

# cuda_q  ->  qasm3
_GRAPH.register_edge("cuda_q", "qasm3", lambda src: cuda_q_to_qasm3(Path(src)))

# roqoqo  ->  qasm2  ->  qasm3  (two hops; BFS will chain them)
# The roqoqo edge payload is (source_path_str, cargo_toml_path_str).
# We store cargo_toml in the payload tuple at ingest() call time.
_GRAPH.register_edge("roqoqo", "qasm2", lambda args: roqoqo_to_qasm2(args))


def _qiskit_file_to_qasm3(source_path_str: str) -> str:
    """Execute a Qiskit handler file and capture its QuantumCircuit as QASM3."""
    import importlib.util
    import sys
    from pathlib import Path as _Path

    source = _Path(source_path_str)
    spec = importlib.util.spec_from_file_location("_ingestion_handler", source)
    if spec is None:
        raise FileNotFoundError(f"Cannot load: {source}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if hasattr(module, "circuit_preparation_fn"):
        qc = module.circuit_preparation_fn()
    elif hasattr(module, "processing"):
        qc = module.processing({})
    else:
        raise UnsupportedFormatError(
            f"Qiskit handler '{source}' must define circuit_preparation_fn or processing"
        )
    return qiskit_to_qasm3(qc)


def ingest(
    source_path: Path,
    payload: dict,
    shots: int,
    cargo_toml: Optional[Path] = None,
) -> NormalizedJobSpec:
    """Detect, convert, and normalise a quantum source file to OpenQASM 3.

    Args:
        source_path: Path to the quantum source file (.py/.cpp/.cu/.rs/.qasm).
        payload:     Arbitrary dict forwarded to the job (e.g. variational params).
        shots:       Number of circuit execution shots.
        cargo_toml:  Path to Cargo.toml for Rust/roqoqo sources. Required iff
                     the detected language is "roqoqo".

    Returns:
        NormalizedJobSpec containing the QASM3 string, metadata, and original payload.
    """
    lang = detect_language(source_path)

    if lang == "qasm3":
        qasm3_str = source_path.read_text(encoding="utf-8")
    elif lang == "roqoqo":
        from .models import MissingManifestError
        if cargo_toml is None:
            raise MissingManifestError(
                "cargo_toml is required for roqoqo Rust sources"
            )
        # Payload for the roqoqo edge is a (source_path, cargo_toml) tuple
        args_payload = (source_path, cargo_toml)
        qasm2_str = _GRAPH.convert(args_payload, "roqoqo", "qasm2")
        qasm3_str = qasm2_to_qasm3(qasm2_str)
    else:
        qasm3_str = _GRAPH.convert(str(source_path), lang, "qasm3")

    metadata = extract_metadata(qasm3_str)
    return NormalizedJobSpec(
        qasm3_str=qasm3_str,
        metadata=metadata,
        payload=payload,
        shots=shots,
        source_language=lang,
    )
