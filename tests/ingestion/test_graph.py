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
