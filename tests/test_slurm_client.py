# tests/test_slurm_client.py
import unittest
from unittest.mock import AsyncMock, MagicMock, patch


class TestSlurmClient(unittest.TestCase):

    def test_submit_job_returns_int(self):
        import asyncio
        from unittest.mock import AsyncMock, patch, MagicMock

        mock_response = MagicMock()
        mock_response.json.return_value = {"job_id": 1042}
        mock_response.raise_for_status = MagicMock()

        async def run():
            with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=mock_response)):
                from src.prefect_flow.slurm_client import SlurmClient
                client = SlurmClient("http://localhost:8001")
                job_id = await client.submit_job(
                    handler_path="handlers/handler.py",
                    payload={"qubit_number": 2},
                    device="aer_simulator",
                    shots=10,
                )
                self.assertEqual(job_id, 1042)

        asyncio.run(run())

    def test_get_job_status_returns_dict(self):
        import asyncio

        mock_response = MagicMock()
        mock_response.json.return_value = {
            "job_id": 1042, "state": "COMPLETED", "steps": []
        }
        mock_response.raise_for_status = MagicMock()

        async def run():
            with patch("httpx.AsyncClient.get", new=AsyncMock(return_value=mock_response)):
                from src.prefect_flow.slurm_client import SlurmClient
                client = SlurmClient("http://localhost:8001")
                status = await client.get_job_status(1042)
                self.assertEqual(status["state"], "COMPLETED")

        asyncio.run(run())

    def test_cancel_job(self):
        import asyncio

        mock_response = MagicMock()
        mock_response.json.return_value = {"cancelled": True}
        mock_response.raise_for_status = MagicMock()

        async def run():
            with patch("httpx.AsyncClient.request", new=AsyncMock(return_value=mock_response)):
                from src.prefect_flow.slurm_client import SlurmClient
                client = SlurmClient("http://localhost:8001")
                result = await client.cancel_job(1042)
                self.assertTrue(result["cancelled"])

        asyncio.run(run())

    def test_get_output(self):
        import asyncio

        mock_response = MagicMock()
        mock_response.json.return_value = {"counts": {"s_00": 5}, "total_shots": 10}
        mock_response.raise_for_status = MagicMock()

        async def run():
            with patch("httpx.AsyncClient.get", new=AsyncMock(return_value=mock_response)):
                from src.prefect_flow.slurm_client import SlurmClient
                client = SlurmClient("http://localhost:8001")
                output = await client.get_output(1042)
                self.assertIn("counts", output)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
