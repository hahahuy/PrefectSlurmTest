# tests/test_tasks.py
import asyncio
import os
import unittest
from unittest.mock import AsyncMock, patch, MagicMock


class TestPrefectTasks(unittest.TestCase):

    def _run(self, coro):
        return asyncio.run(coro)

    def test_setup_job_passes_valid_inputs(self):
        from src.prefect_flow.tasks import setup_job
        result = setup_job.fn(
            handler_path="src/test/handler.py",
            payload={"qubit_number": 2},
        )
        self.assertEqual(result["handler_path"], "src/test/handler.py")
        self.assertEqual(result["payload"], {"qubit_number": 2})

    def test_setup_job_raises_if_handler_missing(self):
        from src.prefect_flow.tasks import setup_job
        with self.assertRaises(FileNotFoundError):
            setup_job.fn(
                handler_path="nonexistent/handler.py",
                payload={"qubit_number": 2},
            )

    def test_setup_job_raises_if_payload_not_dict(self):
        from src.prefect_flow.tasks import setup_job
        with self.assertRaises(TypeError):
            setup_job.fn(
                handler_path="src/test/handler.py",
                payload="not a dict",
            )

    def test_submit_job_returns_job_id(self):
        from src.prefect_flow.tasks import submit_job

        mock_client = MagicMock()
        mock_client.submit_job = AsyncMock(return_value=1042)

        result = self._run(submit_job.fn(
            job_def={
                "handler_path": "src/test/handler.py",
                "payload": {"qubit_number": 2},
                "device": "aer_simulator",
                "shots": 10,
            },
            client=mock_client,
        ))
        self.assertEqual(result, 1042)
        mock_client.submit_job.assert_awaited_once()

    def test_poll_status_returns_completed(self):
        from src.prefect_flow.tasks import poll_status

        mock_client = MagicMock()
        mock_client.get_job_status = AsyncMock(
            side_effect=[
                {"state": "RUNNING", "steps": []},
                {"state": "COMPLETED", "steps": []},
            ]
        )

        result = self._run(poll_status.fn(
            job_id=1042,
            client=mock_client,
            poll_interval=0.01,
            max_poll_seconds=5,
        ))
        self.assertEqual(result, "COMPLETED")

    def test_poll_status_raises_on_failed(self):
        from src.prefect_flow.tasks import poll_status

        mock_client = MagicMock()
        mock_client.get_job_status = AsyncMock(
            return_value={"state": "FAILED", "steps": [], "error": "oops"}
        )

        with self.assertRaises(RuntimeError):
            self._run(poll_status.fn(
                job_id=1042,
                client=mock_client,
                poll_interval=0.01,
                max_poll_seconds=5,
            ))

    def test_poll_status_raises_on_timeout(self):
        from src.prefect_flow.tasks import poll_status

        mock_client = MagicMock()
        mock_client.get_job_status = AsyncMock(
            return_value={"state": "RUNNING", "steps": []}
        )

        with self.assertRaises(TimeoutError):
            self._run(poll_status.fn(
                job_id=1042,
                client=mock_client,
                poll_interval=0.01,
                max_poll_seconds=0.05,
            ))

    def test_collect_result_returns_output(self):
        from src.prefect_flow.tasks import collect_result

        expected = {"counts": {"s_00": 5}, "total_shots": 10}
        mock_client = MagicMock()
        mock_client.get_output = AsyncMock(return_value=expected)

        result = self._run(collect_result.fn(job_id=1042, client=mock_client))
        self.assertEqual(result, expected)


if __name__ == "__main__":
    unittest.main()
