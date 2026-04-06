# Multi-Language Ingestion Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add Python/C++/Rust quantum program ingestion to PrefectSlurmTest via a directed conversion graph normalising all inputs to OpenQASM 3.

**Architecture:** A directed ConversionGraph (BFS path resolution) converts source programs to OpenQASM 3. Language detection fingerprints files by extension + import scan. C++/Rust programs are compiled and run as subprocesses emitting QASM to stdout. The normalised NormalizedJobSpec flows through existing Prefect tasks into a modified P-E-A-F Prepare step.

**Tech Stack:** Python 3.10+, Qiskit >= 1.0, qiskit-aer, openqasm3 lib, g++ (C++ compile), cargo (Rust compile), Prefect 3, FastAPI, Pydantic, unittest/pytest

---

## Task 1 — Create `src/ingestion/models.py` (dataclasses + error types)

- [ ] Create `src/ingestion/__init__.py` (empty)
- [ ] Create `src/ingestion/models.py` with the following content:

```python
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
```

- [ ] Create `tests/ingestion/__init__.py` (empty)
- [ ] Create `tests/ingestion/test_models.py`:

```python
# tests/ingestion/test_models.py
import unittest
from src.ingestion.models import (
    CircuitMetadata, NormalizedJobSpec, IngestionError,
    UnsupportedFormatError, CompileError, IngestionTimeoutError,
    SubprocessRuntimeError, EmptyOutputError, MissingManifestError,
)


class TestCircuitMetadata(unittest.TestCase):
    def test_defaults(self):
        m = CircuitMetadata(num_qubits=2, depth=5)
        self.assertEqual(m.num_qubits, 2)
        self.assertEqual(m.depth, 5)
        self.assertEqual(m.gate_counts, {})

    def test_gate_counts(self):
        m = CircuitMetadata(num_qubits=1, depth=1, gate_counts={"h": 1})
        self.assertEqual(m.gate_counts["h"], 1)


class TestNormalizedJobSpec(unittest.TestCase):
    def test_fields(self):
        meta = CircuitMetadata(num_qubits=3, depth=4)
        spec = NormalizedJobSpec(
            qasm3_str="OPENQASM 3.0;",
            metadata=meta,
            payload={"theta": 0.5},
            shots=512,
            source_language="qiskit",
        )
        self.assertEqual(spec.qasm3_str, "OPENQASM 3.0;")
        self.assertEqual(spec.shots, 512)
        self.assertEqual(spec.source_language, "qiskit")
        self.assertEqual(spec.payload["theta"], 0.5)


class TestErrorHierarchy(unittest.TestCase):
    def test_all_are_ingestion_error(self):
        for cls in (UnsupportedFormatError, CompileError, IngestionTimeoutError,
                    SubprocessRuntimeError, EmptyOutputError, MissingManifestError):
            with self.subTest(cls=cls.__name__):
                self.assertTrue(issubclass(cls, IngestionError))

    def test_compile_error_has_stderr(self):
        e = CompileError("failed", stderr="error: undefined symbol")
        self.assertEqual(e.stderr, "error: undefined symbol")
        self.assertIn("failed", str(e))

    def test_subprocess_runtime_error_has_stderr(self):
        e = SubprocessRuntimeError("crash", stderr="segfault")
        self.assertEqual(e.stderr, "segfault")


if __name__ == "__main__":
    unittest.main()
```

- [ ] Run tests and verify:

```bash
pytest tests/ingestion/test_models.py -v
# Expected: 6 passed
```

- [ ] Commit:

```bash
git add src/ingestion/__init__.py src/ingestion/models.py tests/ingestion/__init__.py tests/ingestion/test_models.py
git commit -m "feat(ingestion): add models — NormalizedJobSpec, CircuitMetadata, error types"
```

---

## Task 2 — Create `src/ingestion/graph.py` (ConversionGraph with BFS)

- [ ] Create `src/ingestion/graph.py`:

```python
# src/ingestion/graph.py
from __future__ import annotations
from collections import deque
from typing import Any, Callable


class ConversionGraph:
    """Directed graph of language nodes with converter-function edges.

    Nodes are string identifiers (e.g. "qiskit", "qasm2", "qasm3").
    Edges are callables that accept a single payload and return the converted payload.
    `convert()` finds the shortest path via BFS and chains the converters.
    """

    def __init__(self) -> None:
        self._nodes: set[str] = set()
        self._edges: dict[tuple[str, str], Callable[[Any], Any]] = {}
        self._adj: dict[str, list[str]] = {}

    def register_node(self, name: str) -> None:
        """Register a language node.  Idempotent."""
        self._nodes.add(name)
        if name not in self._adj:
            self._adj[name] = []

    def register_edge(
        self,
        from_node: str,
        to_node: str,
        converter: Callable[[Any], Any],
    ) -> None:
        """Register a directed conversion edge."""
        for n in (from_node, to_node):
            if n not in self._nodes:
                self.register_node(n)
        self._edges[(from_node, to_node)] = converter
        if to_node not in self._adj[from_node]:
            self._adj[from_node].append(to_node)

    def _bfs_path(self, start: str, end: str) -> list[str] | None:
        """Return the shortest node path from start to end, or None."""
        if start == end:
            return [start]
        visited: set[str] = {start}
        queue: deque[list[str]] = deque([[start]])
        while queue:
            path = queue.popleft()
            for neighbour in self._adj.get(path[-1], []):
                if neighbour == end:
                    return path + [neighbour]
                if neighbour not in visited:
                    visited.add(neighbour)
                    queue.append(path + [neighbour])
        return None

    def convert(self, payload: Any, from_node: str, to_node: str) -> Any:
        """Convert payload from from_node to to_node along the shortest path."""
        from .models import UnsupportedFormatError
        path = self._bfs_path(from_node, to_node)
        if path is None:
            raise UnsupportedFormatError(
                f"No conversion path from '{from_node}' to '{to_node}'"
            )
        result = payload
        for i in range(len(path) - 1):
            edge_key = (path[i], path[i + 1])
            converter = self._edges[edge_key]
            result = converter(result)
        return result
```

- [ ] Create `tests/ingestion/test_graph.py`:

```python
# tests/ingestion/test_graph.py
import unittest
from src.ingestion.graph import ConversionGraph
from src.ingestion.models import UnsupportedFormatError


class TestConversionGraph(unittest.TestCase):
    def _graph_abc(self) -> ConversionGraph:
        g = ConversionGraph()
        g.register_node("a")
        g.register_node("b")
        g.register_node("c")
        g.register_edge("a", "b", lambda x: x + "_ab")
        g.register_edge("b", "c", lambda x: x + "_bc")
        return g

    def test_direct_conversion(self):
        g = self._graph_abc()
        self.assertEqual(g.convert("start", "a", "b"), "start_ab")

    def test_chained_conversion(self):
        g = self._graph_abc()
        self.assertEqual(g.convert("start", "a", "c"), "start_ab_bc")

    def test_identity_same_node(self):
        g = self._graph_abc()
        self.assertEqual(g.convert("x", "b", "b"), "x")

    def test_no_path_raises(self):
        g = self._graph_abc()
        with self.assertRaises(UnsupportedFormatError):
            g.convert("x", "c", "a")  # no reverse edge

    def test_unknown_node_raises(self):
        g = self._graph_abc()
        with self.assertRaises(UnsupportedFormatError):
            g.convert("x", "a", "z")

    def test_register_node_idempotent(self):
        g = ConversionGraph()
        g.register_node("x")
        g.register_node("x")
        self.assertIn("x", g._nodes)

    def test_register_edge_auto_creates_nodes(self):
        g = ConversionGraph()
        g.register_edge("p", "q", lambda x: x)
        self.assertIn("p", g._nodes)
        self.assertIn("q", g._nodes)

    def test_shortest_path_preferred(self):
        g = ConversionGraph()
        # a->b->c is 2 hops; a->c is 1 hop
        g.register_edge("a", "b", lambda x: x + "_via_b")
        g.register_edge("b", "c", lambda x: x + "_to_c")
        g.register_edge("a", "c", lambda x: x + "_direct")
        result = g.convert("v", "a", "c")
        self.assertEqual(result, "v_direct")


if __name__ == "__main__":
    unittest.main()
```

- [ ] Run tests:

```bash
pytest tests/ingestion/test_graph.py -v
# Expected: 8 passed
```

- [ ] Commit:

```bash
git add src/ingestion/graph.py tests/ingestion/test_graph.py
git commit -m "feat(ingestion): add ConversionGraph with BFS path resolution"
```

---

## Task 3 — Create `src/ingestion/detectors.py` (language fingerprinting)

- [ ] Create `src/ingestion/detectors.py`:

```python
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

_QASM_VERSION_RE = re.compile(r"OPENQASM\s+(\d+)", re.IGNORECASE)

_IMPORT_SIGNATURES: list[tuple[str, str]] = [
    ("qiskit", r"from\s+qiskit|import\s+qiskit"),
    ("cuda_q", r"#include\s+[<"]cudaq|import\s+cudaq"),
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
        f"Cannot determine QASM version in '{source_path}': no OPENQASM header found"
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
        f"Unrecognised source language in '{source_path}'"
    )
```

- [ ] Create `tests/ingestion/test_detectors.py`:

```python
# tests/ingestion/test_detectors.py
import tempfile
import unittest
from pathlib import Path
from src.ingestion.detectors import detect_language
from src.ingestion.models import UnsupportedFormatError


def _write(suffix: str, content: str) -> Path:
    f = tempfile.NamedTemporaryFile(suffix=suffix, mode="w", delete=False, encoding="utf-8")
    f.write(content)
    f.close()
    return Path(f.name)


class TestDetectLanguage(unittest.TestCase):
    def test_qiskit_py(self):
        p = _write(".py", "from qiskit import QuantumCircuit
")
        self.assertEqual(detect_language(p), "qiskit")

    def test_generic_py(self):
        p = _write(".py", "import numpy as np
")
        self.assertEqual(detect_language(p), "python_generic")

    def test_cpp_is_cuda_q(self):
        p = _write(".cpp", "#include &lt;cudaq&gt;\nint main() {}")
        self.assertEqual(detect_language(p), "cuda_q")

    def test_cu_is_cuda_q(self):
        p = _write(".cu", "#include &lt;cudaq&gt;\n")
        self.assertEqual(detect_language(p), "cuda_q")

    def test_rs_is_roqoqo(self):
        p = _write(".rs", "use roqoqo::Circuit;
")
        self.assertEqual(detect_language(p), "roqoqo")

    def test_qasm2_file(self):
        p = _write(".qasm", "OPENQASM 2.0;
include "qelib1.inc";
")
        self.assertEqual(detect_language(p), "qasm2")

    def test_qasm3_file(self):
        p = _write(".qasm", "OPENQASM 3.0;
qubit[2] q;
")
        self.assertEqual(detect_language(p), "qasm3")

    def test_qasm_no_header_raises(self):
        p = _write(".qasm", "// no header
")
        with self.assertRaises(UnsupportedFormatError):
            detect_language(p)

    def test_unknown_ext_with_qiskit_import(self):
        p = _write(".txt", "import qiskit
")
        self.assertEqual(detect_language(p), "qiskit")

    def test_unknown_ext_no_signature_raises(self):
        p = _write(".xyz", "hello world
")
        with self.assertRaises(UnsupportedFormatError):
            detect_language(p)


if __name__ == "__main__":
    unittest.main()
```

- [ ] Run tests:

```bash
pytest tests/ingestion/test_detectors.py -v
# Expected: 10 passed
```

- [ ] Commit:

```bash
git add src/ingestion/detectors.py tests/ingestion/test_detectors.py
git commit -m "feat(ingestion): add detect_language — extension + import-scan fingerprinting"
```

---

## Task 4 — Create `src/ingestion/converters/qiskit_to_qasm3.py`

- [ ] Create `src/ingestion/converters/__init__.py` (empty)
- [ ] Create `src/ingestion/converters/qiskit_to_qasm3.py`:

```python
# src/ingestion/converters/qiskit_to_qasm3.py
from __future__ import annotations
from qiskit import QuantumCircuit  # type: ignore
from qiskit import qasm3  # type: ignore


def qiskit_to_qasm3(qc: QuantumCircuit) -> str:
    """Serialise a Qiskit QuantumCircuit to an OpenQASM 3 string."""
    return qasm3.dumps(qc)
```

- [ ] Create `tests/ingestion/test_qiskit_to_qasm3.py`:

```python
# tests/ingestion/test_qiskit_to_qasm3.py
import unittest
from qiskit import QuantumCircuit
from src.ingestion.converters.qiskit_to_qasm3 import qiskit_to_qasm3


class TestQiskitToQasm3(unittest.TestCase):
    def test_bell_circuit(self):
        qc = QuantumCircuit(2)
        qc.h(0)
        qc.cx(0, 1)
        qc.measure_all()
        result = qiskit_to_qasm3(qc)
        self.assertIn("OPENQASM 3", result)

    def test_single_qubit(self):
        qc = QuantumCircuit(1)
        qc.x(0)
        result = qiskit_to_qasm3(qc)
        self.assertIsInstance(result, str)
        self.assertTrue(len(result) > 0)

    def test_returns_string(self):
        qc = QuantumCircuit(3)
        qc.h([0, 1, 2])
        result = qiskit_to_qasm3(qc)
        self.assertIsInstance(result, str)

    def test_empty_circuit(self):
        qc = QuantumCircuit(0)
        result = qiskit_to_qasm3(qc)
        self.assertIsInstance(result, str)


if __name__ == "__main__":
    unittest.main()
```

- [ ] Run tests:

```bash
pytest tests/ingestion/test_qiskit_to_qasm3.py -v
# Expected: 4 passed
```

- [ ] Commit:

```bash
git add src/ingestion/converters/__init__.py src/ingestion/converters/qiskit_to_qasm3.py tests/ingestion/test_qiskit_to_qasm3.py
git commit -m "feat(ingestion): add qiskit_to_qasm3 converter"
```

---

## Task 5 — Create `src/ingestion/converters/qasm2_to_qasm3.py`

- [ ] Create `src/ingestion/converters/qasm2_to_qasm3.py`:

```python
# src/ingestion/converters/qasm2_to_qasm3.py
from __future__ import annotations
from qiskit import qasm2, qasm3  # type: ignore


def qasm2_to_qasm3(qasm2_str: str) -> str:
    """Convert an OpenQASM 2.0 string to OpenQASM 3 via Qiskit round-trip."""
    qc = qasm2.loads(qasm2_str)
    return qasm3.dumps(qc)
```

- [ ] Create `tests/ingestion/test_qasm2_to_qasm3.py`:

```python
# tests/ingestion/test_qasm2_to_qasm3.py
import unittest
from src.ingestion.converters.qasm2_to_qasm3 import qasm2_to_qasm3

_BELL_QASM2 = """OPENQASM 2.0;
include "qelib1.inc";
qreg q[2];
creg c[2];
h q[0];
cx q[0],q[1];
measure q[0] -> c[0];
measure q[1] -> c[1];
"""


class TestQasm2ToQasm3(unittest.TestCase):
    def test_bell_roundtrip(self):
        result = qasm2_to_qasm3(_BELL_QASM2)
        self.assertIn("OPENQASM 3", result)

    def test_returns_string(self):
        result = qasm2_to_qasm3(_BELL_QASM2)
        self.assertIsInstance(result, str)

    def test_single_gate(self):
        src = "OPENQASM 2.0;
include "qelib1.inc";
qreg q[1];
h q[0];
"
        result = qasm2_to_qasm3(src)
        self.assertIn("OPENQASM 3", result)

    def test_invalid_qasm2_raises(self):
        with self.assertRaises(Exception):
            qasm2_to_qasm3("this is not valid qasm")


if __name__ == "__main__":
    unittest.main()
```

- [ ] Run tests:

```bash
pytest tests/ingestion/test_qasm2_to_qasm3.py -v
# Expected: 4 passed (test_invalid_qasm2_raises may raise qasm2.QASM2ParseError or similar)
```

- [ ] Commit:

```bash
git add src/ingestion/converters/qasm2_to_qasm3.py tests/ingestion/test_qasm2_to_qasm3.py
git commit -m "feat(ingestion): add qasm2_to_qasm3 converter via Qiskit round-trip"
```

---

## Task 6 — Create `src/ingestion/subprocess_runner.py`

- [ ] Create `src/ingestion/subprocess_runner.py`:

```python
# src/ingestion/subprocess_runner.py
from __future__ import annotations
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

_CPP_COMPILE_TIMEOUT_S: int = 60
_CPP_RUN_TIMEOUT_S: int = 30
_RUST_BUILD_TIMEOUT_S: int = 120
_RUST_RUN_TIMEOUT_S: int = 30


def compile_and_run_cpp(source: Path) -> str:
    """Compile *source* with g++ and run the binary.  Returns stdout (QASM)."""
    gpp = shutil.which("g++")
    if gpp is None:
        raise CompileError("g++ not found on PATH")

    with tempfile.TemporaryDirectory() as tmpdir:
        binary = Path(tmpdir) / "cudaq_prog"
        try:
            compile_result = subprocess.run(
                [gpp, str(source), "-o", str(binary)],
                capture_output=True,
                text=True,
                timeout=_CPP_COMPILE_TIMEOUT_S,
            )
        except subprocess.TimeoutExpired as exc:
            raise IngestionTimeoutError(
                f"g++ compilation timed out after {_CPP_COMPILE_TIMEOUT_S}s"
            ) from exc

        if compile_result.returncode != 0:
            raise CompileError(
                f"g++ returned {compile_result.returncode} for '{source}'",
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
    import re
    text = cargo_toml.read_text(encoding="utf-8")
    # [[bin]] name = "foo"
    m = re.search(r'\[\[bin\]\].*?name\s*=\s*"'([^'"]+)''', text, re.DOTALL)
    if m:
        return m.group(1)
    # [package] name = "foo"
    m = re.search(r'\[package\].*?name\s*=\s*"'([^'"]+)''', text, re.DOTALL)
    if m:
        return m.group(1)
    # Fallback: use directory name
    return crate_dir.name
```

- [ ] Create `tests/ingestion/test_subprocess_runner.py`:

```python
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
        with patch("src.ingestion.subprocess_runner.shutil.which", return_value="/usr/bin/g++"),              patch("src.ingestion.subprocess_runner.subprocess.run", return_value=mock_result):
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
        with patch("src.ingestion.subprocess_runner.shutil.which", return_value="/usr/bin/g++"),              patch("src.ingestion.subprocess_runner.subprocess.run", side_effect=lambda *a, **kw: next(results)):
            with self.assertRaises(SubprocessRuntimeError):
                compile_and_run_cpp(Path("dummy.cpp"))

    def test_empty_stdout_raises(self):
        compile_ok = MagicMock()
        compile_ok.returncode = 0
        run_empty = MagicMock()
        run_empty.returncode = 0
        run_empty.stdout = "   "
        results = iter([compile_ok, run_empty])
        with patch("src.ingestion.subprocess_runner.shutil.which", return_value="/usr/bin/g++"),              patch("src.ingestion.subprocess_runner.subprocess.run", side_effect=lambda *a, **kw: next(results)):
            with self.assertRaises(EmptyOutputError):
                compile_and_run_cpp(Path("dummy.cpp"))

    @unittest.skipUnless(shutil.which("g++") is not None, "g++ not available")
    def test_hello_world_cpp(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "hello.cpp"
            src.write_text('#include &lt;iostream&gt;\nint main(){std::cout<<"OPENQASM 3.0;\\n";}')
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
```

- [ ] Run tests:

```bash
pytest tests/ingestion/test_subprocess_runner.py -v
# Expected: 5 passed (test_hello_world_cpp skipped if g++ absent)
```

- [ ] Commit:

```bash
git add src/ingestion/subprocess_runner.py tests/ingestion/test_subprocess_runner.py
git commit -m "feat(ingestion): add subprocess_runner — compile/run C++ and Rust sources"
```

---

## Task 7 — Create `src/ingestion/converters/cuda_q_subprocess.py`

- [ ] Create `src/ingestion/converters/cuda_q_subprocess.py`:

```python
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
```

- [ ] Create `tests/ingestion/test_cuda_q_subprocess.py`:

```python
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
            return "OPENQASM 3.0;
qubit[1] q;
h q[0];"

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
```

- [ ] Run tests:

```bash
pytest tests/ingestion/test_cuda_q_subprocess.py -v
# Expected: 3 passed
```

- [ ] Commit:

```bash
git add src/ingestion/converters/cuda_q_subprocess.py tests/ingestion/test_cuda_q_subprocess.py
git commit -m "feat(ingestion): add cuda_q_to_qasm3 converter via subprocess"
```

---

## Task 8 — Create `src/ingestion/converters/roqoqo_subprocess.py`

- [ ] Create `src/ingestion/converters/roqoqo_subprocess.py`:

```python
# src/ingestion/converters/roqoqo_subprocess.py
from __future__ import annotations
from pathlib import Path
from ..models import MissingManifestError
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
    from ..models import UnsupportedFormatError
    import re
    # Gate calls look like: <name> <args>; or <name>(<params>) <args>;
    gate_pattern = re.compile(r"^\s*([a-z][a-z0-9_]*)\s*[\(;]", re.MULTILINE | re.IGNORECASE)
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
```

- [ ] Create `tests/ingestion/test_roqoqo_subprocess.py`:

```python
# tests/ingestion/test_roqoqo_subprocess.py
import unittest
from pathlib import Path
from unittest.mock import patch

from src.ingestion.converters.roqoqo_subprocess import roqoqo_to_qasm2
from src.ingestion.models import MissingManifestError, CompileError


class TestRoqoqoToQasm2(unittest.TestCase):
    def test_none_cargo_toml_raises(self):
        with self.assertRaises(MissingManifestError):
            roqoqo_to_qasm2((Path("src/main.rs"), None))

    def test_delegates_to_compile_and_run_rust(self):
        captured = {}

        def mock_run(source, cargo_toml):
            captured["source"] = source
            captured["cargo_toml"] = cargo_toml
            return "OPENQASM 2.0;
qreg q[1];
h q[0];"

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
            return_value="OPENQASM 2.0;",
        ):
            result = roqoqo_to_qasm2((Path("main.rs"), Path("Cargo.toml")))
            self.assertIsInstance(result, str)


if __name__ == "__main__":
    unittest.main()
```

- [ ] Run tests:

```bash
pytest tests/ingestion/test_roqoqo_subprocess.py -v
# Expected: 4 passed
```

- [ ] Commit:

```bash
git add src/ingestion/converters/roqoqo_subprocess.py tests/ingestion/test_roqoqo_subprocess.py
git commit -m "feat(ingestion): add roqoqo_to_qasm2 converter via Rust subprocess"
```

---

## Task 9 — Create `src/ingestion/metadata.py`

- [ ] Create `src/ingestion/metadata.py`:

```python
# src/ingestion/metadata.py
from __future__ import annotations
from qiskit import qasm3, transpile  # type: ignore
from qiskit_aer import AerSimulator  # type: ignore
from .models import CircuitMetadata


def extract_metadata(qasm3_str: str) -> CircuitMetadata:
    """Parse a QASM 3 string and return circuit metadata.

    Uses qiskit.qasm3.loads() to parse, then transpile() against AerSimulator
    to get a hardware-mapped depth and gate counts.
    """
    qc = qasm3.loads(qasm3_str)
    backend = AerSimulator()
    tqc = transpile(qc, backend=backend, optimization_level=0)
    gate_counts: dict[str, int] = dict(tqc.count_ops())
    return CircuitMetadata(
        num_qubits=tqc.num_qubits,
        depth=tqc.depth(),
        gate_counts=gate_counts,
    )
```

- [ ] Create `tests/ingestion/test_metadata.py`:

```python
# tests/ingestion/test_metadata.py
import unittest
from qiskit import QuantumCircuit, qasm3
from src.ingestion.metadata import extract_metadata
from src.ingestion.models import CircuitMetadata


def _bell_qasm3() -> str:
    qc = QuantumCircuit(2)
    qc.h(0)
    qc.cx(0, 1)
    qc.measure_all()
    return qasm3.dumps(qc)


class TestExtractMetadata(unittest.TestCase):
    def test_returns_circuit_metadata(self):
        result = extract_metadata(_bell_qasm3())
        self.assertIsInstance(result, CircuitMetadata)

    def test_num_qubits_correct(self):
        result = extract_metadata(_bell_qasm3())
        self.assertEqual(result.num_qubits, 2)

    def test_depth_positive(self):
        result = extract_metadata(_bell_qasm3())
        self.assertGreater(result.depth, 0)

    def test_gate_counts_is_dict(self):
        result = extract_metadata(_bell_qasm3())
        self.assertIsInstance(result.gate_counts, dict)
        self.assertTrue(len(result.gate_counts) > 0)

    def test_single_qubit_circuit(self):
        qc = QuantumCircuit(1)
        qc.x(0)
        result = extract_metadata(qasm3.dumps(qc))
        self.assertEqual(result.num_qubits, 1)

    def test_invalid_qasm3_raises(self):
        with self.assertRaises(Exception):
            extract_metadata("this is not valid qasm3")


if __name__ == "__main__":
    unittest.main()
```

- [ ] Run tests:

```bash
pytest tests/ingestion/test_metadata.py -v
# Expected: 6 passed
```

- [ ] Commit:

```bash
git add src/ingestion/metadata.py tests/ingestion/test_metadata.py
git commit -m "feat(ingestion): add extract_metadata — parse QASM3, return CircuitMetadata"
```

---

## Task 10 — Create `src/ingestion/pipeline.py` (ingest entry point)

- [ ] Create `src/ingestion/pipeline.py`:

```python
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
```

- [ ] Create `tests/ingestion/test_pipeline.py`:

```python
# tests/ingestion/test_pipeline.py
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.ingestion.models import (
    CircuitMetadata, MissingManifestError, NormalizedJobSpec, UnsupportedFormatError,
)
from src.ingestion.pipeline import ingest


def _make_qasm3_file(tmp_dir: str) -> Path:
    from qiskit import QuantumCircuit, qasm3
    qc = QuantumCircuit(2)
    qc.h(0)
    qc.cx(0, 1)
    qc.measure_all()
    p = Path(tmp_dir) / "bell.qasm"
    p.write_text(qasm3.dumps(qc), encoding="utf-8")
    return p


class TestIngest(unittest.TestCase):
    def test_qasm3_file_returns_normalized_spec(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = _make_qasm3_file(tmp)
            spec = ingest(p, payload={"theta": 0.1}, shots=256)
            self.assertIsInstance(spec, NormalizedJobSpec)
            self.assertEqual(spec.shots, 256)
            self.assertEqual(spec.payload["theta"], 0.1)
            self.assertEqual(spec.source_language, "qasm3")

    def test_qasm3_metadata_populated(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = _make_qasm3_file(tmp)
            spec = ingest(p, payload={}, shots=512)
            self.assertIsInstance(spec.metadata, CircuitMetadata)
            self.assertEqual(spec.metadata.num_qubits, 2)
            self.assertGreater(spec.metadata.depth, 0)

    def test_roqoqo_missing_cargo_toml_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "main.rs"
            src.write_text("use roqoqo::Circuit;
", encoding="utf-8")
            with self.assertRaises(MissingManifestError):
                ingest(src, payload={}, shots=100, cargo_toml=None)

    def test_unsupported_file_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "circuit.xyz"
            src.write_text("random stuff", encoding="utf-8")
            with self.assertRaises(UnsupportedFormatError):
                ingest(src, payload={}, shots=100)

    def test_qasm2_file_converts_to_qasm3(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "circuit.qasm"
            src.write_text(
                'OPENQASM 2.0;
include "qelib1.inc";
qreg q[1];
h q[0];
',
                encoding="utf-8",
            )
            spec = ingest(src, payload={}, shots=128)
            self.assertEqual(spec.source_language, "qasm2")
            self.assertIn("OPENQASM 3", spec.qasm3_str)

    def test_cuda_q_delegates_and_returns_spec(self):
        fake_qasm3 = "OPENQASM 3.0;
qubit[1] q;
h q[0];"
        fake_meta = CircuitMetadata(num_qubits=1, depth=1, gate_counts={"h": 1})
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "prog.cpp"
            src.write_text("#include &lt;cudaq&gt;", encoding="utf-8")
            with patch("src.ingestion.pipeline.cuda_q_to_qasm3", return_value=fake_qasm3),                  patch("src.ingestion.pipeline.extract_metadata", return_value=fake_meta):
                spec = ingest(src, payload={}, shots=64)
        self.assertEqual(spec.source_language, "cuda_q")
        self.assertEqual(spec.qasm3_str, fake_qasm3)

    def test_qiskit_py_file_returns_spec(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "handler.py"
            src.write_text(
                "from qiskit import QuantumCircuit
"
                "def circuit_preparation_fn():
"
                "    qc = QuantumCircuit(1)
"
                "    qc.h(0)
"
                "    return qc
",
                encoding="utf-8",
            )
            spec = ingest(src, payload={}, shots=100)
        self.assertEqual(spec.source_language, "qiskit")
        self.assertIn("OPENQASM 3", spec.qasm3_str)


if __name__ == "__main__":
    unittest.main()
```

- [ ] Run tests:

```bash
pytest tests/ingestion/test_pipeline.py -v
# Expected: 7 passed
```

- [ ] Commit:

```bash
git add src/ingestion/pipeline.py tests/ingestion/test_pipeline.py
git commit -m "feat(ingestion): add ingest() pipeline — detect, graph-convert, extract metadata"
```

---

## Task 11 — Modify `src/mock_slurm/models.py`

**Impact:** `JobSubmit` and `JobRecord` are Pydantic models used by `Scheduler.submit()`, `executor.execute_job()`, and the FastAPI server.  Adding optional fields is backward-compatible; the validator adds a constraint.

- [ ] Edit `src/mock_slurm/models.py` — add `ir_payload` field and validator to both `JobSubmit` and `JobRecord`:

```python
# src/mock_slurm/models.py  (complete replacement)
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, model_validator


class JobState(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    TIMEOUT = "TIMEOUT"


class StepState(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class StepInfo(BaseModel):
    name: str
    state: StepState = StepState.PENDING
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    duration_s: Optional[float] = None
    error: Optional[str] = None


class JobSubmit(BaseModel):
    handler_path: str = ""
    payload: dict
    device: str = "aer_simulator"
    shots: int = 1024
    ir_payload: Optional[str] = None

    @model_validator(mode="after")
    def _require_handler_or_ir(self) -> "JobSubmit":
        if not self.handler_path and self.ir_payload is None:
            raise ValueError(
                "JobSubmit requires at least one of 'handler_path' or 'ir_payload'"
            )
        return self


class JobRecord(BaseModel):
    job_id: int
    handler_path: str = ""
    payload: dict
    device: str
    shots: int
    state: JobState = JobState.PENDING
    submitted_at: datetime
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    steps: list[StepInfo] = Field(
        default_factory=lambda: [
            StepInfo(name="prepare"),
            StepInfo(name="execute"),
            StepInfo(name="analyse"),
            StepInfo(name="finalize"),
        ]
    )
    error: Optional[str] = None
    ir_payload: Optional[str] = None


class JobSubmitResponse(BaseModel):
    job_id: int
```

- [ ] Create `tests/test_models_ir.py` (to avoid polluting existing test suite):

```python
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
        qasm = "OPENQASM 3.0;
qubit[1] q;
"
        r = self._record(ir_payload=qasm)
        self.assertEqual(r.ir_payload, qasm)

    def test_model_serialises_ir_payload(self):
        qasm = "OPENQASM 3.0;"
        r = self._record(ir_payload=qasm)
        d = r.model_dump()
        self.assertEqual(d["ir_payload"], qasm)


if __name__ == "__main__":
    unittest.main()
```

- [ ] Run existing tests to verify no regressions, then new tests:

```bash
pytest tests/ -v
# Expected: all previously passing tests still pass; 8 new tests pass
```

- [ ] Commit:

```bash
git add src/mock_slurm/models.py tests/test_models_ir.py
git commit -m "feat(mock_slurm): add ir_payload to JobSubmit/JobRecord; validator requires handler_path or ir_payload"
```

---

## Task 12 — Modify `src/mock_slurm/scheduler.py`

**Change:** Pass `ir_payload=req.ir_payload` when constructing `JobRecord` inside `Scheduler.submit()`.

- [ ] Edit `src/mock_slurm/scheduler.py` — update `Scheduler.submit()`:

Replace the `record = JobRecord(...)` block (lines 67-74) with:

```python
            record = JobRecord(
                job_id=job_id,
                handler_path=req.handler_path,
                payload=req.payload,
                device=req.device,
                shots=req.shots,
                submitted_at=datetime.now(timezone.utc),
                ir_payload=req.ir_payload,
            )
```

- [ ] Create `tests/test_scheduler_ir.py`:

```python
# tests/test_scheduler_ir.py
import threading
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from src.mock_slurm.models import JobRecord, JobSubmit
from src.mock_slurm.scheduler import Scheduler


class TestSchedulerIrPayload(unittest.TestCase):
    def setUp(self):
        # Patch execute_job to avoid actual execution
        self._patcher = patch("src.mock_slurm.scheduler.execute_job")
        self._mock_execute = self._patcher.start()
        self._scheduler = Scheduler(max_workers=1)

    def tearDown(self):
        self._patcher.stop()

    def test_ir_payload_propagated_to_record(self):
        qasm = "OPENQASM 3.0;
qubit[1] q;
h q[0];"
        req = JobSubmit(handler_path="", payload={}, ir_payload=qasm)
        job_id = self._scheduler.submit(req)
        record = self._scheduler.get(job_id)
        self.assertIsNotNone(record)
        self.assertEqual(record.ir_payload, qasm)

    def test_no_ir_payload_stays_none(self):
        req = JobSubmit(handler_path="/fake/handler.py", payload={})
        job_id = self._scheduler.submit(req)
        record = self._scheduler.get(job_id)
        self.assertIsNone(record.ir_payload)

    def test_handler_path_propagated(self):
        req = JobSubmit(handler_path="/handlers/bell.py", payload={"x": 1})
        job_id = self._scheduler.submit(req)
        record = self._scheduler.get(job_id)
        self.assertEqual(record.handler_path, "/handlers/bell.py")


if __name__ == "__main__":
    unittest.main()
```

- [ ] Run full test suite:

```bash
pytest tests/ -v
# Expected: all previously passing + 3 new tests pass
```

- [ ] Commit:

```bash
git add src/mock_slurm/scheduler.py tests/test_scheduler_ir.py
git commit -m "feat(mock_slurm): pass ir_payload through Scheduler.submit into JobRecord"
```

---

## Task 13 — Modify `src/mock_slurm/executor.py`

**Change:** In the Prepare step, when `record.ir_payload is not None`, load the circuit directly from QASM3 instead of calling `_load_handler()`.

- [ ] Edit `src/mock_slurm/executor.py` — replace the Prepare step try block (starting at `_log(record.job_id, "prepare", ...)":

Find this block:

```python
    try:
        _log(record.job_id, "prepare", f"loading handler: {record.handler_path}")
        handler_module, prep_fn, post_fn, contract = _load_handler(record.handler_path)
        _log(record.job_id, "prepare", f"contract: {contract}")

        if contract == "main":
            set_payload(record.payload)
            _log(record.job_id, "prepare", "calling circuit_preparation_fn()")
            qc = prep_fn()
        else:
            _log(record.job_id, "prepare", "calling processing()")
            qc = prep_fn(record.payload)
```

Replace with:

```python
    try:
        if record.ir_payload is not None:
            _log(record.job_id, "prepare", "loading circuit from ir_payload (QASM3)")
            from qiskit import qasm3  # type: ignore
            qc = qasm3.loads(record.ir_payload)
            handler_module = None
            contract = "ir"
            _log(record.job_id, "prepare", f"circuit loaded: {qc.num_qubits} qubits")
        else:
            _log(record.job_id, "prepare", f"loading handler: {record.handler_path}")
            handler_module, prep_fn, post_fn, contract = _load_handler(record.handler_path)
            _log(record.job_id, "prepare", f"contract: {contract}")

            if contract == "main":
                set_payload(record.payload)
                _log(record.job_id, "prepare", "calling circuit_preparation_fn()")
                qc = prep_fn()
            else:
                _log(record.job_id, "prepare", "calling processing()")
                qc = prep_fn(record.payload)
```

Also update the finalize step: when `contract == "ir"`, post_fn is not available.  Find the finalize block and add a guard:

```python
    try:
        if contract == "ir":
            # No post-processing function for IR-submitted jobs
            _log(record.job_id, "finalize", "ir contract: skipping post_processing_fn")
            output = {}
        else:
            fn_name = "post_processing_fn" if contract == "main" else "post_processing"
            _log(record.job_id, "finalize", f"calling {fn_name}()")
            output = post_fn(result_obj)
```

- [ ] Create `tests/test_executor_ir.py`:

```python
# tests/test_executor_ir.py
import io
import base64
import json
import threading
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch, MagicMock

from qiskit import QuantumCircuit, qasm3, qpy

from src.mock_slurm.models import JobRecord, JobState, StepState
from src.mock_slurm.executor import execute_job, JOBS_DIR


def _make_record(job_id: int, ir_payload: str | None = None, handler_path: str = "") -> JobRecord:
    return JobRecord(
        job_id=job_id,
        handler_path=handler_path,
        payload={},
        device="aer_simulator",
        shots=128,
        submitted_at=datetime.now(timezone.utc),
        ir_payload=ir_payload,
    )


def _bell_qasm3() -> str:
    qc = QuantumCircuit(2)
    qc.h(0)
    qc.cx(0, 1)
    qc.measure_all()
    return qasm3.dumps(qc)


class TestExecutorIrPayload(unittest.TestCase):
    def test_ir_payload_prepare_step_loads_circuit(self):
        """When ir_payload is set, Prepare step loads the circuit without a handler."""
        qasm_str = _bell_qasm3()
        record = _make_record(job_id=90001, ir_payload=qasm_str)
        cancel = threading.Event()

        # Provide a fake _run_circuit response so execute step does not run Aer
        fake_hist = {"00": 64, "11": 64}

        def fake_run_circuit(qpy_b64, shots, device):
            from qiskit.result import Result
            from qiskit_aer import AerSimulator
            from qiskit import transpile
            buf = io.BytesIO(base64.b64decode(qpy_b64))
            circuits = qpy.load(buf)
            backend = AerSimulator()
            tqc = transpile(circuits[0], backend=backend)
            result = backend.run(tqc, shots=shots).result()
            return result.to_dict()

        from src.mock_slurm import executor as _exec
        original_dir = _exec.JOBS_DIR
        with tempfile.TemporaryDirectory() as tmp:
            _exec.JOBS_DIR = Path(tmp)
            try:
                with patch.object(_exec._PROCESS_POOL, "submit") as mock_pool:
                    future = MagicMock()
                    future.result.side_effect = lambda: fake_run_circuit(
                        json.loads((Path(tmp) / "90001" / "circuit.json").read_text())["qpy_b64"],
                        128, "aer_simulator"
                    )
                    mock_pool.return_value = future
                    with patch("src.mock_slurm.executor.extract_analysis", return_value={"histogram": fake_hist, "execution_time_ms": 10, "shots": 128}):
                        execute_job(record, cancel)
            finally:
                _exec.JOBS_DIR = original_dir

        prepare_step = record.steps[0]
        self.assertEqual(prepare_step.state, StepState.COMPLETED, prepare_step.error)

    def test_ir_payload_skips_load_handler(self):
        """_load_handler must NOT be called when ir_payload is present."""
        qasm_str = _bell_qasm3()
        record = _make_record(job_id=90002, ir_payload=qasm_str)
        cancel = threading.Event()
        cancel.set()  # Cancel immediately after prepare

        from src.mock_slurm import executor as _exec
        with tempfile.TemporaryDirectory() as tmp:
            _exec.JOBS_DIR = Path(tmp)
            try:
                with patch("src.mock_slurm.executor._load_handler") as mock_lh:
                    execute_job(record, cancel)
                    mock_lh.assert_not_called()
            finally:
                _exec.JOBS_DIR = Path("jobs")


if __name__ == "__main__":
    unittest.main()
```

- [ ] Run full test suite:

```bash
pytest tests/ -v
# Expected: all previously passing + 2 new executor tests pass
```

- [ ] Commit:

```bash
git add src/mock_slurm/executor.py tests/test_executor_ir.py
git commit -m "feat(mock_slurm): executor Prepare step accepts ir_payload QASM3 circuit"
```

---

## Task 14 — Modify `src/prefect_flow/slurm_client.py` and `src/prefect_flow/tasks.py`

### 14a — `slurm_client.py`

**Change:** Add `ir_payload: str | None = None` parameter to `submit_job()`.  Include it in the POST body only when set.

- [ ] Edit `src/prefect_flow/slurm_client.py` — update `submit_job()`:

```python
    async def submit_job(
        self,
        handler_path: str = "",
        payload: dict = None,
        device: str = "aer_simulator",
        shots: int = 1024,
        ir_payload: str | None = None,
    ) -> int:
        if payload is None:
            payload = {}
        body: dict = {
            "handler_path": handler_path,
            "payload": payload,
            "device": device,
            "shots": shots,
        }
        if ir_payload is not None:
            body["ir_payload"] = ir_payload
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{self.base_url}/jobs",
                json=body,
                timeout=10.0,
            )
            resp.raise_for_status()
            return resp.json()["job_id"]
```

### 14b — `tasks.py`

**Changes:**
1. Add `ingest_job` Prefect task that calls `ingest()` and returns the `NormalizedJobSpec`.
2. Update `submit_job` to forward `ir_payload` from `job_def` if present.
3. Update `setup_job` to accept either `handler_path` or `ir_payload` (at least one required).

- [ ] Edit `src/prefect_flow/tasks.py` — complete replacement:

```python
# src/prefect_flow/tasks.py
from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any, Optional

from prefect import task

from .slurm_client import SlurmClient

SLURM_URL = os.getenv("SLURM_URL", "http://localhost:8001")


@task(name="setup-job")
def setup_job(
    handler_path: str = "",
    payload: Any = None,
    device: str = "aer_simulator",
    shots: int = 1024,
    ir_payload: Optional[str] = None,
) -> dict:
    """Validate inputs before submission.

    Either handler_path (existing handler file) or ir_payload (pre-ingested QASM3)
    must be supplied.
    """
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        raise TypeError(f"Payload must be a dict, got {type(payload).__name__}")
    if not handler_path and ir_payload is None:
        raise ValueError("setup_job requires either 'handler_path' or 'ir_payload'")
    if handler_path and not os.path.isfile(handler_path):
        raise FileNotFoundError(f"Handler not found: {handler_path}")
    return {
        "handler_path": handler_path,
        "payload": payload,
        "device": device,
        "shots": shots,
        "ir_payload": ir_payload,
    }


@task(name="ingest-job")
def ingest_job(
    source_path: str,
    payload: dict,
    shots: int = 1024,
    cargo_toml: Optional[str] = None,
) -> dict:
    """Run the ingestion pipeline on *source_path* and return a job_def dict
    containing the normalised QASM3 in 'ir_payload'.

    Args:
        source_path:  Path to the quantum source file (.py/.cpp/.cu/.rs/.qasm).
        payload:      Variational params or other job-level metadata.
        shots:        Number of simulation shots.
        cargo_toml:   Path to Cargo.toml for Rust/roqoqo sources.

    Returns:
        A job_def dict ready for `submit_job`.
    """
    from src.ingestion.pipeline import ingest

    cargo_path = Path(cargo_toml) if cargo_toml else None
    spec = ingest(
        source_path=Path(source_path),
        payload=payload,
        shots=shots,
        cargo_toml=cargo_path,
    )
    return {
        "handler_path": "",
        "payload": spec.payload,
        "device": "aer_simulator",
        "shots": spec.shots,
        "ir_payload": spec.qasm3_str,
    }


@task(name="submit-job", retries=3, retry_delay_seconds=2)
async def submit_job(
    job_def: dict,
    client: SlurmClient | None = None,
) -> int:
    """POST to Mock Slurm; returns integer job_id."""
    c = client or SlurmClient(SLURM_URL)
    return await c.submit_job(
        handler_path=job_def.get("handler_path", ""),
        payload=job_def.get("payload", {}),
        device=job_def.get("device", "aer_simulator"),
        shots=job_def.get("shots", 1024),
        ir_payload=job_def.get("ir_payload"),
    )


@task(name="poll-status", retries=5, retry_delay_seconds=1)
async def poll_status(
    job_id: int,
    client: SlurmClient | None = None,
    poll_interval: float = 2.0,
    max_poll_seconds: float = 300.0,
) -> str:
    """Poll until terminal state; return final state string."""
    c = client or SlurmClient(SLURM_URL)
    terminal = {"COMPLETED", "FAILED", "CANCELLED", "TIMEOUT"}
    elapsed = 0.0
    attempt = 0

    while elapsed < max_poll_seconds:
        status = await c.get_job_status(job_id)
        state = status["state"]
        if state in terminal:
            if state == "FAILED":
                raise RuntimeError(
                    f"Job {job_id} FAILED: {status.get('error', 'unknown error')}"
                )
            if state == "CANCELLED":
                raise RuntimeError(f"Job {job_id} was CANCELLED")
            return state
        sleep_time = min(poll_interval * (2 ** attempt), 60.0)
        await asyncio.sleep(sleep_time)
        elapsed += sleep_time
        attempt += 1

    raise TimeoutError(
        f"Job {job_id} did not complete within {max_poll_seconds}s"
    )


@task(name="collect-result")
async def collect_result(
    job_id: int,
    client: SlurmClient | None = None,
) -> dict:
    """Fetch output.json from Mock Slurm."""
    c = client or SlurmClient(SLURM_URL)
    return await c.get_output(job_id)


@task(name="cancel-job")
async def cancel_job(
    job_id: int,
    client: SlurmClient | None = None,
) -> dict:
    """Send DELETE /jobs/{id} to Mock Slurm."""
    c = client or SlurmClient(SLURM_URL)
    return await c.cancel_job(job_id)
```

- [ ] Create `tests/test_tasks_ir.py`:

```python
# tests/test_tasks_ir.py
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from src.prefect_flow.tasks import setup_job, ingest_job, submit_job
from src.ingestion.models import NormalizedJobSpec, CircuitMetadata


class TestSetupJobIr(unittest.TestCase):
    def test_ir_payload_only_accepted(self):
        result = setup_job.fn(handler_path="", payload={}, ir_payload="OPENQASM 3.0;")
        self.assertEqual(result["ir_payload"], "OPENQASM 3.0;")

    def test_handler_path_only_accepted(self):
        import tempfile, os
        with tempfile.NamedTemporaryFile(suffix=".py", delete=False) as tmp:
            tmp.write(b"")
            path = tmp.name
        try:
            result = setup_job.fn(handler_path=path, payload={})
            self.assertEqual(result["handler_path"], path)
            self.assertIsNone(result["ir_payload"])
        finally:
            os.unlink(path)

    def test_neither_raises(self):
        with self.assertRaises(ValueError):
            setup_job.fn(handler_path="", payload={}, ir_payload=None)

    def test_non_dict_payload_raises(self):
        with self.assertRaises(TypeError):
            setup_job.fn(handler_path="", payload="bad", ir_payload="OPENQASM 3.0;")


class TestIngestJobTask(unittest.TestCase):
    def test_returns_job_def_with_ir_payload(self):
        fake_meta = CircuitMetadata(num_qubits=2, depth=3)
        fake_spec = NormalizedJobSpec(
            qasm3_str="OPENQASM 3.0;
qubit[2] q;",
            metadata=fake_meta,
            payload={"theta": 0.5},
            shots=256,
            source_language="qiskit",
        )
        with patch("src.prefect_flow.tasks.ingest", return_value=fake_spec):
            result = ingest_job.fn("/path/handler.py", {"theta": 0.5}, shots=256)
        self.assertEqual(result["ir_payload"], "OPENQASM 3.0;
qubit[2] q;")
        self.assertEqual(result["shots"], 256)
        self.assertEqual(result["handler_path"], "")

    def test_cargo_toml_forwarded(self):
        fake_meta = CircuitMetadata(num_qubits=1, depth=1)
        fake_spec = NormalizedJobSpec(
            qasm3_str="OPENQASM 3.0;",
            metadata=fake_meta,
            payload={},
            shots=100,
            source_language="roqoqo",
        )
        captured = {}
        def mock_ingest(source_path, payload, shots, cargo_toml):
            captured["cargo_toml"] = cargo_toml
            return fake_spec
        with patch("src.prefect_flow.tasks.ingest", side_effect=mock_ingest):
            ingest_job.fn("/crate/main.rs", {}, shots=100, cargo_toml="/crate/Cargo.toml")
        from pathlib import Path
        self.assertEqual(captured["cargo_toml"], Path("/crate/Cargo.toml"))


class TestSubmitJobIrForwarding(unittest.IsolatedAsyncioTestCase):
    async def test_ir_payload_forwarded_to_client(self):
        mock_client = AsyncMock()
        mock_client.submit_job = AsyncMock(return_value=42)
        job_def = {
            "handler_path": "",
            "payload": {},
            "device": "aer_simulator",
            "shots": 128,
            "ir_payload": "OPENQASM 3.0;",
        }
        result = await submit_job.fn(job_def, client=mock_client)
        self.assertEqual(result, 42)
        mock_client.submit_job.assert_called_once_with(
            handler_path="",
            payload={},
            device="aer_simulator",
            shots=128,
            ir_payload="OPENQASM 3.0;",
        )

    async def test_no_ir_payload_forwards_none(self):
        mock_client = AsyncMock()
        mock_client.submit_job = AsyncMock(return_value=7)
        job_def = {"handler_path": "h.py", "payload": {}, "device": "aer_simulator", "shots": 1024}
        await submit_job.fn(job_def, client=mock_client)
        _, kwargs = mock_client.submit_job.call_args
        self.assertIsNone(kwargs.get("ir_payload"))


if __name__ == "__main__":
    unittest.main()
```

- [ ] Run full test suite:

```bash
pytest tests/ -v
# Expected: all previously passing + 9 new task tests pass
```

- [ ] Commit:

```bash
git add src/prefect_flow/slurm_client.py src/prefect_flow/tasks.py tests/test_tasks_ir.py
git commit -m "feat(prefect): add ingest_job task; forward ir_payload through submit_job and SlurmClient"
```

---

## Task 15 — Integration test: end-to-end Qiskit .py → OpenQASM3 → Slurm execution

This task verifies that a Qiskit  handler file can be fully ingested, normalised, submitted as , and executed by the P-E-A-F pipeline without using .

- [ ] Create `tests/test_integration_ingestion.py`:

```python
# tests/test_integration_ingestion.py
"""
Integration test: Qiskit handler -> ingest() -> ir_payload -> Scheduler.submit()
-> execute_job() Prepare step loads from ir_payload -> execution completes.

Requires: pytest, qiskit >= 1.0, qiskit-aer installed.
Does NOT start a live FastAPI server — tests the scheduler/executor directly.
"""
import io
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from qiskit import QuantumCircuit, qasm3


HANDLER_SOURCE = """
from qiskit import QuantumCircuit

def circuit_preparation_fn():
    qc = QuantumCircuit(2)
    qc.h(0)
    qc.cx(0, 1)
    qc.measure_all()
    return qc

def post_processing_fn(result):
    counts = result.get_counts()
    return {"counts": counts}
"""


class TestIngestionToExecution(unittest.TestCase):
    def _write_handler(self, tmp: str) -> Path:
        p = Path(tmp) / "bell_handler.py"
        p.write_text(HANDLER_SOURCE, encoding="utf-8")
        return p

    def test_qiskit_handler_ingested_and_executed_via_ir_payload(self):
        """Full path: .py -> ingest() -> NormalizedJobSpec -> JobSubmit(ir_payload) ->
        Scheduler.submit() -> execute_job() completes with COMPLETED state."""
        from src.ingestion.pipeline import ingest
        from src.mock_slurm.models import JobState, JobSubmit
        from src.mock_slurm.scheduler import Scheduler

        with tempfile.TemporaryDirectory() as tmp:
            handler_path = self._write_handler(tmp)

            # Step 1: Ingest
            spec = ingest(source_path=handler_path, payload={}, shots=128)
            self.assertIn("OPENQASM 3", spec.qasm3_str)
            self.assertEqual(spec.source_language, "qiskit")
            self.assertEqual(spec.metadata.num_qubits, 2)

            # Step 2: Submit via Scheduler using ir_payload
            jobs_dir = Path(tmp) / "jobs"
            jobs_dir.mkdir()
            scheduler = Scheduler(max_workers=1, jobs_dir=jobs_dir)
            req = JobSubmit(
                handler_path="",
                payload={},
                shots=128,
                ir_payload=spec.qasm3_str,
            )
            job_id = scheduler.submit(req)

            # Step 3: Wait for completion (max 30s)
            deadline = time.time() + 30.0
            record = None
            while time.time() < deadline:
                record = scheduler.get(job_id)
                if record and record.state in (
                    JobState.COMPLETED, JobState.FAILED, JobState.CANCELLED
                ):
                    break
                time.sleep(0.25)

            self.assertIsNotNone(record, "No record found for job_id")
            self.assertEqual(
                record.state,
                JobState.COMPLETED,
                f"Job ended in {record.state}: {record.error}",
            )

    def test_qasm3_file_ingested_and_executed(self):
        """A raw .qasm OPENQASM 3 file should pass through ingestion unchanged
        and execute correctly."""
        from src.ingestion.pipeline import ingest
        from src.mock_slurm.models import JobState, JobSubmit
        from src.mock_slurm.scheduler import Scheduler

        qc = QuantumCircuit(1)
        qc.h(0)
        qc.measure_all()
        qasm_str = qasm3.dumps(qc)

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "simple.qasm"
            src.write_text(qasm_str, encoding="utf-8")

            spec = ingest(source_path=src, payload={}, shots=64)
            self.assertEqual(spec.source_language, "qasm3")

            jobs_dir = Path(tmp) / "jobs"
            jobs_dir.mkdir()
            scheduler = Scheduler(max_workers=1, jobs_dir=jobs_dir)
            req = JobSubmit(handler_path="", payload={}, shots=64, ir_payload=spec.qasm3_str)
            job_id = scheduler.submit(req)

            deadline = time.time() + 30.0
            record = None
            while time.time() < deadline:
                record = scheduler.get(job_id)
                if record and record.state in (
                    JobState.COMPLETED, JobState.FAILED, JobState.CANCELLED
                ):
                    break
                time.sleep(0.25)

            self.assertIsNotNone(record)
            self.assertEqual(
                record.state,
                JobState.COMPLETED,
                f"Job ended in {record.state}: {record.error}",
            )

    def test_qasm2_file_ingested_and_executed(self):
        """A .qasm OPENQASM 2.0 file is converted to QASM3 and executed."""
        from src.ingestion.pipeline import ingest
        from src.mock_slurm.models import JobState, JobSubmit
        from src.mock_slurm.scheduler import Scheduler

        qasm2_str = (
            'OPENQASM 2.0;
'
            'include "qelib1.inc";
'
            'qreg q[2];
'
            'creg c[2];
'
            'h q[0];
'
            'cx q[0],q[1];
'
            'measure q[0] -> c[0];
'
            'measure q[1] -> c[1];
'
        )

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "bell.qasm"
            src.write_text(qasm2_str, encoding="utf-8")

            spec = ingest(source_path=src, payload={}, shots=256)
            self.assertEqual(spec.source_language, "qasm2")
            self.assertIn("OPENQASM 3", spec.qasm3_str)

            jobs_dir = Path(tmp) / "jobs"
            jobs_dir.mkdir()
            scheduler = Scheduler(max_workers=1, jobs_dir=jobs_dir)
            req = JobSubmit(handler_path="", payload={}, shots=256, ir_payload=spec.qasm3_str)
            job_id = scheduler.submit(req)

            deadline = time.time() + 30.0
            record = None
            while time.time() < deadline:
                record = scheduler.get(job_id)
                if record and record.state in (
                    JobState.COMPLETED, JobState.FAILED, JobState.CANCELLED
                ):
                    break
                time.sleep(0.25)

            self.assertIsNotNone(record)
            self.assertEqual(
                record.state,
                JobState.COMPLETED,
                f"Job ended in {record.state}: {record.error}",
            )


if __name__ == "__main__":
    unittest.main()
```

- [ ] Run integration tests (slower — involves actual Aer simulation):

```bash
pytest tests/test_integration_ingestion.py -v --timeout=60
# Expected: 3 passed
```

- [ ] Run full suite to confirm no regressions:

```bash
pytest tests/ -v
# Expected: 99 original + ~55 new = ~154 passed, 0 failed
```

- [ ] Commit:

```bash
git add tests/test_integration_ingestion.py
git commit -m "test(ingestion): add integration tests — qiskit/qasm3/qasm2 end-to-end via ir_payload"
```

---

## Summary

| Task | Files | Tests added |
|------|-------|-------------|
| 1 | src/ingestion/models.py | 6 |
| 2 | src/ingestion/graph.py | 8 |
| 3 | src/ingestion/detectors.py | 10 |
| 4 | src/ingestion/converters/qiskit_to_qasm3.py | 4 |
| 5 | src/ingestion/converters/qasm2_to_qasm3.py | 4 |
| 6 | src/ingestion/subprocess_runner.py | 5 |
| 7 | src/ingestion/converters/cuda_q_subprocess.py | 3 |
| 8 | src/ingestion/converters/roqoqo_subprocess.py | 4 |
| 9 | src/ingestion/metadata.py | 6 |
| 10 | src/ingestion/pipeline.py | 7 |
| 11 | src/mock_slurm/models.py (modify) | 8 |
| 12 | src/mock_slurm/scheduler.py (modify) | 3 |
| 13 | src/mock_slurm/executor.py (modify) | 2 |
| 14 | src/prefect_flow/slurm_client.py, src/prefect_flow/tasks.py (modify) | 9 |
| 15 | tests/test_integration_ingestion.py | 3 |

**Total new tests: ~82**  |  **New files: 14**  |  **Modified files: 4**
