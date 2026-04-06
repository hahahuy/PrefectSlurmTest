import sys, os, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import quapp_utils


class TestCountsSafe(unittest.TestCase):
    def test_prefixes_keys(self):
        self.assertEqual(quapp_utils.counts_safe({"00": 512, "11": 512}),
                         {"s_00": 512, "s_11": 512})

    def test_empty_dict(self):
        self.assertEqual(quapp_utils.counts_safe({}), {})


class TestPayloadContext(unittest.TestCase):
    def setUp(self):
        quapp_utils.set_payload(None)

    def test_get_payload_returns_none_initially(self):
        self.assertIsNone(quapp_utils.get_payload())

    def test_set_and_get_payload(self):
        quapp_utils.set_payload({"n": 3})
        self.assertEqual(quapp_utils.get_payload(), {"n": 3})

    def test_set_payload_replaces_previous(self):
        quapp_utils.set_payload({"a": 1})
        quapp_utils.set_payload({"b": 2})
        self.assertEqual(quapp_utils.get_payload(), {"b": 2})


class TestExtractAnalysis(unittest.TestCase):
    class _FakeResult:
        def get_counts(self):
            return {"00": 400, "11": 600}

    def test_returns_required_keys(self):
        r = quapp_utils.extract_analysis(self._FakeResult(), 1.23, 1000)
        for key in ("histogram", "provider_job_id", "job_status",
                    "execution_time_ms", "shots"):
            self.assertIn(key, r)

    def test_histogram_values(self):
        r = quapp_utils.extract_analysis(self._FakeResult(), 0.5, 1000)
        self.assertEqual(r["histogram"], {"00": 400, "11": 600})

    def test_execution_time_ms_rounded(self):
        r = quapp_utils.extract_analysis(self._FakeResult(), 1.5, 500)
        self.assertEqual(r["execution_time_ms"], 1500)

    def test_shots_passed_through(self):
        r = quapp_utils.extract_analysis(self._FakeResult(), 0.1, 777)
        self.assertEqual(r["shots"], 777)

    def test_job_status_done(self):
        r = quapp_utils.extract_analysis(self._FakeResult(), 0.1, 100)
        self.assertEqual(r["job_status"], "DONE")

    def test_get_counts_failure_returns_empty_histogram(self):
        class _Bad:
            def get_counts(self):
                raise RuntimeError("oops")
        r = quapp_utils.extract_analysis(_Bad(), 0.1, 100)
        self.assertEqual(r["histogram"], {})
        self.assertEqual(r["job_status"], "ERROR")


import dataclasses
import qiskit
from quapp_utils import HandlerContext, QuappResult


class TestHandlerContext(unittest.TestCase):
    def test_fields_accessible(self):
        ctx = HandlerContext(
            input={"n": 2},
            shots=1024,
            device_name="aer_simulator",
            provider_tag="LOCAL",
            job_id="job-001",
            callback_url=None,
        )
        self.assertEqual(ctx.input, {"n": 2})
        self.assertEqual(ctx.shots, 1024)
        self.assertEqual(ctx.device_name, "aer_simulator")
        self.assertEqual(ctx.provider_tag, "LOCAL")
        self.assertEqual(ctx.job_id, "job-001")
        self.assertIsNone(ctx.callback_url)

    def test_is_dataclass(self):
        self.assertTrue(dataclasses.is_dataclass(HandlerContext))


class TestQuappResult(unittest.TestCase):
    def _make(self, **overrides):
        defaults = dict(
            raw=object(),
            histogram={"00": 512, "11": 512},
            execution_time=500,
            shots=1024,
            provider_job_id="local",
            job_status="DONE",
            calibration_snapshot=None,
            transpiler_version=None,
            qubit_layout=None,
            circuit_depth_before=None,
            circuit_depth_after=None,
            swap_count=None,
        )
        defaults.update(overrides)
        return QuappResult(**defaults)

    def test_raw_accessible(self):
        sentinel = object()
        r = self._make(raw=sentinel)
        self.assertIs(r.raw, sentinel)

    def test_new_fields_default_none(self):
        r = self._make()
        self.assertIsNone(r.calibration_snapshot)
        self.assertIsNone(r.transpiler_version)
        self.assertIsNone(r.qubit_layout)
        self.assertIsNone(r.circuit_depth_before)
        self.assertIsNone(r.circuit_depth_after)
        self.assertIsNone(r.swap_count)

    def test_is_dataclass(self):
        self.assertTrue(dataclasses.is_dataclass(QuappResult))


class TestExtractAnalysisExtended(unittest.TestCase):
    class _FakeResult:
        def get_counts(self):
            return {"00": 400, "11": 600}

    def _make_qc(self, n=1):
        from qiskit import QuantumCircuit
        qc = QuantumCircuit(n, n)
        qc.h(0)
        qc.measure(0, 0)
        return qc

    def test_returns_new_reproducibility_keys(self):
        from qiskit import QuantumCircuit, transpile
        from qiskit_aer import AerSimulator
        qc = self._make_qc()
        backend = AerSimulator()
        tqc = transpile(qc, backend=backend, optimization_level=1)
        r = quapp_utils.extract_analysis(
            self._FakeResult(), 0.5, 1024, backend=backend,
            original_circuit=qc, transpiled_circuit=tqc,
        )
        for key in ("calibration_snapshot", "transpiler_version", "qubit_layout",
                    "circuit_depth_before", "circuit_depth_after", "swap_count"):
            self.assertIn(key, r)

    def test_transpiler_version_is_string(self):
        from qiskit import QuantumCircuit, transpile
        from qiskit_aer import AerSimulator
        qc = self._make_qc()
        backend = AerSimulator()
        tqc = transpile(qc, backend=backend, optimization_level=1)
        r = quapp_utils.extract_analysis(
            self._FakeResult(), 0.5, 1024, backend=backend,
            original_circuit=qc, transpiled_circuit=tqc,
        )
        self.assertIsInstance(r["transpiler_version"], str)
        self.assertIn("qiskit", r["transpiler_version"])

    def test_circuit_depth_before_and_after_are_ints(self):
        from qiskit import QuantumCircuit, transpile
        from qiskit_aer import AerSimulator
        qc = self._make_qc()
        backend = AerSimulator()
        tqc = transpile(qc, backend=backend, optimization_level=1)
        r = quapp_utils.extract_analysis(
            self._FakeResult(), 0.5, 1024, backend=backend,
            original_circuit=qc, transpiled_circuit=tqc,
        )
        self.assertIsInstance(r["circuit_depth_before"], int)
        self.assertIsInstance(r["circuit_depth_after"], int)

    def test_swap_count_is_int(self):
        from qiskit import QuantumCircuit, transpile
        from qiskit_aer import AerSimulator
        qc = self._make_qc()
        backend = AerSimulator()
        tqc = transpile(qc, backend=backend, optimization_level=1)
        r = quapp_utils.extract_analysis(
            self._FakeResult(), 0.5, 1024, backend=backend,
            original_circuit=qc, transpiled_circuit=tqc,
        )
        self.assertIsInstance(r["swap_count"], int)

    def test_backward_compat_no_kwargs(self):
        r = quapp_utils.extract_analysis(self._FakeResult(), 0.5, 1024)
        self.assertIn("histogram", r)
        self.assertIsNone(r.get("calibration_snapshot"))


from quapp_utils import (
    QuappError, PreparationError, TranspilationError,
    ExecutionError, AnalysisError, PostProcessingError, QuotaError,
)


class TestErrorTaxonomy(unittest.TestCase):
    def test_quapp_error_is_exception(self):
        self.assertTrue(issubclass(QuappError, Exception))

    def test_all_subclasses_inherit_quapp_error(self):
        for cls in (PreparationError, TranspilationError, ExecutionError,
                    AnalysisError, PostProcessingError, QuotaError):
            self.assertTrue(issubclass(cls, QuappError), f"{cls} not subclass of QuappError")

    def test_fields_set_on_raise(self):
        try:
            raise PreparationError(
                stage="preparation",
                message="circuit raised",
                recovery_hint="Fix circuit_preparation_fn",
            )
        except PreparationError as e:
            self.assertEqual(e.stage, "preparation")
            self.assertEqual(e.message, "circuit raised")
            self.assertEqual(e.recovery_hint, "Fix circuit_preparation_fn")

    def test_execution_error_is_catchable_as_quapp_error(self):
        with self.assertRaises(QuappError):
            raise ExecutionError(
                stage="execution",
                message="timeout",
                recovery_hint="Retry",
            )

    def test_quota_error_has_required_fields(self):
        e = QuotaError(stage="execution", message="rate limit", recovery_hint="Wait")
        self.assertEqual(e.stage, "execution")


from quapp_utils import BackendAdapter, BackendRegistry


class _FakeAdapter(BackendAdapter):
    def create_backend(self):
        return object()
    def backend_name(self) -> str:
        return "fake"


class TestBackendRegistry(unittest.TestCase):
    def setUp(self):
        self._saved = dict(BackendRegistry._registry)

    def tearDown(self):
        BackendRegistry._registry.clear()
        BackendRegistry._registry.update(self._saved)

    def test_register_and_get(self):
        BackendRegistry.register("FAKE", _FakeAdapter)
        adapter = BackendRegistry.get("FAKE")
        self.assertIsInstance(adapter, _FakeAdapter)

    def test_get_unknown_tag_raises_value_error(self):
        with self.assertRaises(ValueError):
            BackendRegistry.get("NONEXISTENT_TAG_XYZ")

    def test_register_replaces_existing(self):
        BackendRegistry.register("FAKE", _FakeAdapter)

        class _Another(BackendAdapter):
            def create_backend(self): return None
            def backend_name(self): return "another"

        BackendRegistry.register("FAKE", _Another)
        self.assertIsInstance(BackendRegistry.get("FAKE"), _Another)

    def test_aer_simulator_registered_by_default(self):
        adapter = BackendRegistry.get("aer_simulator")
        self.assertIsNotNone(adapter.create_backend())


from quapp_utils import PollStrategy, FixedIntervalPoller


class TestPollStrategy(unittest.TestCase):
    def test_fixed_interval_poller_is_poll_strategy(self):
        self.assertTrue(issubclass(FixedIntervalPoller, PollStrategy))

    def test_fixed_interval_poller_poll_returns_immediately_on_done(self):
        call_count = {"n": 0}

        def fetch_status(handle):
            call_count["n"] += 1
            return "DONE"

        poller = FixedIntervalPoller(interval=0.01, max_duration=5.0)
        result = poller.poll("handle", fetch_status, on_heartbeat=lambda: None)
        self.assertEqual(result, "DONE")
        self.assertEqual(call_count["n"], 1)

    def test_fixed_interval_poller_poll_retries_until_done(self):
        statuses = iter(["RUNNING", "RUNNING", "DONE"])

        def fetch_status(handle):
            return next(statuses)

        poller = FixedIntervalPoller(interval=0.001, max_duration=5.0)
        result = poller.poll("handle", fetch_status, on_heartbeat=lambda: None)
        self.assertEqual(result, "DONE")

    def test_fixed_interval_poller_raises_execution_error_on_timeout(self):
        from quapp_utils import ExecutionError
        poller = FixedIntervalPoller(interval=0.001, max_duration=0.005)
        with self.assertRaises(ExecutionError):
            poller.poll("handle", lambda h: "RUNNING", on_heartbeat=lambda: None)


if __name__ == "__main__":
    unittest.main()
