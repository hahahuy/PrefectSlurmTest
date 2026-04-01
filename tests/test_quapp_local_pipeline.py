"""
Integration tests for run_pipeline() using in-memory handler modules.
We monkey-patch importlib to inject fake handler modules.
"""
import sys, os, types, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import patch, MagicMock
from qiskit import QuantumCircuit

import quapp_utils


def _make_handler_module(prep_fn, post_fn, prep_name="processing", post_name="post_processing"):
    mod = types.ModuleType("handler")
    setattr(mod, prep_name, prep_fn)
    setattr(mod, post_name, post_fn)
    return mod


class _FakeCounts:
    def get_counts(self):
        return {"00": 500, "11": 500}

class _FakeJob:
    def result(self):
        return _FakeCounts()

class _FakeBackend:
    def run(self, qc, shots=1024):
        return _FakeJob()


class TestLoadHandlerDualContract(unittest.TestCase):

    def _load(self, mod):
        spec = MagicMock()
        spec.loader.exec_module = lambda m: None
        with patch("importlib.util.spec_from_file_location", return_value=spec), \
             patch("importlib.util.module_from_spec", return_value=mod), \
             patch("os.path.isfile", return_value=True):
            from quapp_local import load_handler
            return load_handler("fake_handler.py")

    def test_legacy_contract_accepted(self):
        mod = _make_handler_module(
            lambda payload: QuantumCircuit(1), lambda r: {},
            "processing", "post_processing"
        )
        prep_fn, post_fn, contract = self._load(mod)
        self.assertEqual(contract, "legacy")
        self.assertIsNotNone(prep_fn)

    def test_main_contract_accepted(self):
        mod = _make_handler_module(
            lambda: QuantumCircuit(1), lambda r: {},
            "circuit_preparation_fn", "post_processing_fn"
        )
        prep_fn, post_fn, contract = self._load(mod)
        self.assertEqual(contract, "main")

    def test_missing_both_prep_functions_exits(self):
        mod = types.ModuleType("handler")
        mod.post_processing = lambda r: {}
        with self.assertRaises(SystemExit):
            self._load(mod)

    def test_missing_both_post_functions_exits(self):
        mod = types.ModuleType("handler")
        mod.processing = lambda p: QuantumCircuit(1)
        with self.assertRaises(SystemExit):
            self._load(mod)


class TestRunPipelineAnalysisStage(unittest.TestCase):

    def _run(self, prep_name, prep_fn, post_name, post_fn):
        import quapp_local
        mod = _make_handler_module(prep_fn, post_fn, prep_name, post_name)
        spec = MagicMock()
        spec.loader.exec_module = lambda m: None
        backend_factory = lambda: _FakeBackend()
        logged = []
        with patch("importlib.util.spec_from_file_location", return_value=spec), \
             patch("importlib.util.module_from_spec", return_value=mod), \
             patch("os.path.isfile", return_value=True), \
             patch("quapp_local.transpile", side_effect=lambda qc, **kw: qc), \
             patch("quapp_local.show_circuit"), \
             patch("quapp_local.show_histogram"), \
             patch("quapp_local.show_json_output"), \
             patch("quapp_local.show_analysis_summary"), \
             patch("builtins.print", side_effect=lambda *a, **kw: logged.append(str(a))):
            quapp_local.run_pipeline(
                "fake_handler.py", "aer_simulator", backend_factory, 1024, {"n": 2}
            )
        return logged

    def test_analysis_triggered_logged(self):
        logs = self._run(
            "processing", lambda p: QuantumCircuit(1),
            "post_processing", lambda r: {"ok": True}
        )
        combined = " ".join(logs)
        self.assertIn("ANALYSIS_TRIGGERED", combined)

    def test_analysis_passed_logged(self):
        logs = self._run(
            "circuit_preparation_fn", lambda: QuantumCircuit(1),
            "post_processing_fn", lambda r: {"ok": True}
        )
        combined = " ".join(logs)
        self.assertIn("ANALYSIS_PASSED", combined)

    def test_legacy_payload_injected(self):
        received = {}
        def prep(payload):
            received["payload"] = payload
            return QuantumCircuit(1)
        self._run("processing", prep, "post_processing", lambda r: {})
        self.assertEqual(received.get("payload"), {"n": 2})

    def test_main_contract_payload_via_get_payload(self):
        received = {}
        def prep():
            received["payload"] = quapp_utils.get_payload()
            return QuantumCircuit(1)
        self._run("circuit_preparation_fn", prep, "post_processing_fn", lambda r: {})
        self.assertEqual(received.get("payload"), {"n": 2})


from quapp_utils import HandlerContext, QuappResult


class TestHandlerContextInjection(unittest.TestCase):

    def _run(self, prep_name, prep_fn, post_name, post_fn, payload=None):
        import quapp_local
        mod = _make_handler_module(prep_fn, post_fn, prep_name, post_name)
        spec = MagicMock()
        spec.loader.exec_module = lambda m: None
        backend_factory = lambda: _FakeBackend()
        with patch("importlib.util.spec_from_file_location", return_value=spec), \
             patch("importlib.util.module_from_spec", return_value=mod), \
             patch("os.path.isfile", return_value=True), \
             patch("quapp_local.transpile", side_effect=lambda qc, **kw: qc), \
             patch("quapp_local.show_circuit"), \
             patch("quapp_local.show_histogram"), \
             patch("quapp_local.show_json_output"), \
             patch("quapp_local.show_analysis_summary"), \
             patch("builtins.print"):
            quapp_local.run_pipeline(
                "fake_handler.py", "aer_simulator", backend_factory,
                1024, payload or {"n": 2}
            )

    def test_main_contract_prep_receives_handler_context(self):
        received = {}
        def prep(ctx):
            received["ctx"] = ctx
            return QuantumCircuit(1)
        self._run("circuit_preparation_fn", prep, "post_processing_fn", lambda r: {})
        self.assertIn("ctx", received)
        self.assertIsInstance(received["ctx"], HandlerContext)

    def test_handler_context_fields_populated(self):
        received = {}
        def prep(ctx):
            received["ctx"] = ctx
            return QuantumCircuit(1)
        self._run("circuit_preparation_fn", prep, "post_processing_fn",
                  lambda r: {}, payload={"key": "val"})
        ctx = received["ctx"]
        self.assertEqual(ctx.input, {"key": "val"})
        self.assertEqual(ctx.shots, 1024)
        self.assertEqual(ctx.device_name, "aer_simulator")

    def test_legacy_zero_arg_handler_still_works_via_shim(self):
        called = {"n": 0}
        def prep():
            called["n"] += 1
            return QuantumCircuit(1)
        self._run("circuit_preparation_fn", prep, "post_processing_fn", lambda r: {})
        self.assertEqual(called["n"], 1)

    def test_post_fn_receives_quapp_result(self):
        received = {}
        def post(result):
            received["result"] = result
            return {}
        self._run("circuit_preparation_fn", lambda ctx: QuantumCircuit(1),
                  "post_processing_fn", post)
        self.assertIn("result", received)
        self.assertIsInstance(received["result"], QuappResult)

    def test_quapp_result_raw_attribute_is_job_result(self):
        received = {}
        def post(result):
            received["result"] = result
            return {}
        self._run("circuit_preparation_fn", lambda ctx: QuantumCircuit(1),
                  "post_processing_fn", post)
        self.assertTrue(hasattr(received["result"].raw, "get_counts"))


if __name__ == "__main__":
    unittest.main()
