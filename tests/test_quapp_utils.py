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


if __name__ == "__main__":
    unittest.main()
