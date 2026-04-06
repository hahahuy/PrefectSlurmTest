# src/ingestion/models.py
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class CircuitMetadata:
    num_qubits: int
    depth: int
    gate_counts: dict[str, int] = field(default_factory=dict)


@dataclass
class NormalizedJobSpec:
    qasm3_str: str
    metadata: CircuitMetadata
    payload: dict
    shots: int
    source_language: str


class IngestionError(Exception):
    """Base class for all ingestion errors."""


class UnsupportedFormatError(IngestionError):
    """Raised when no conversion path exists for the detected language."""


class CompileError(IngestionError):
    """Raised when g++ or cargo fails to compile source code."""
    def __init__(self, message: str, stderr: str = "") -> None:
        super().__init__(message)
        self.stderr = stderr


class IngestionTimeoutError(IngestionError):
    """Raised when a subprocess exceeds its time limit."""


class SubprocessRuntimeError(IngestionError):
    """Raised when a compiled binary exits non-zero."""
    def __init__(self, message: str, stderr: str = "") -> None:
        super().__init__(message)
        self.stderr = stderr


class EmptyOutputError(IngestionError):
    """Raised when a subprocess emits no stdout."""


class MissingManifestError(IngestionError):
    """Raised when Cargo.toml is required but not provided."""
