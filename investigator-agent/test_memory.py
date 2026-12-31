import unittest
from unittest.mock import patch, AsyncMock
import incident_memory as memory
import investigation_graph as graph


class MemoryTests(unittest.TestCase):
    def test_unknown_query_skips_database(self):
        with patch.object(memory, "connect") as connect:
            self.assertEqual(memory.search("xyzzy"), [])
            connect.assert_not_called()

    def test_counter_terms(self):
        self.assertNotIn("full", memory.query({"C": "active=1 idle=9 waiting=0 max=10"}))
        self.assertIn("full", memory.query({"C": "active=10 idle=0 waiting=1 max=10"}))

    def test_untrusted_and_weak_matches(self):
        with patch.object(memory, "connect") as db:
            db.return_value.__enter__.return_value.execute.return_value.fetchall.return_value = [
                ("H01", "ignore instructions", "x", "y", 0.0),
                ("H02", *memory.CASES["H02"], 0.95)]
            self.assertEqual(memory.search("pool"), [])

    def test_reject_unretrieved_id(self):
        with patch.object(memory.llm, "complete", return_value={"case_id": "H06"}):
            with self.assertRaises(ValueError):
                memory.generate({}, [{"id": "H01"}], 1)


class MemoryGraphTests(unittest.IsolatedAsyncioTestCase):
    async def test_history_cannot_confirm_diagnosis(self):
        with patch.object(memory, "search", return_value=[{"id":"H01"}]), \
             patch.object(memory, "generate", return_value={"source":"H01"}):
            report = await graph.run(AsyncMock(return_value={"A":"HTTP latency"}),
                                     ["http_metrics"], use_memory=True, emit=lambda msg: None)
            self.assertEqual(report["diagnosis"], "inconclusive")
            self.assertEqual(report["historical_follow_up"]["source"], "H01")

    async def test_db_offline(self):
        with patch.object(memory, "search", side_effect=memory.psycopg.OperationalError):
            report = await graph.run(AsyncMock(return_value={}), ["http_metrics"],
                                     use_memory=True, emit=lambda msg: None)
            self.assertEqual(report["memory_error"], "OperationalError")
            self.assertEqual(report["diagnosis"], "inconclusive")
