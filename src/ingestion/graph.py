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
