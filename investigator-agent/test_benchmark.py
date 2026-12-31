import json
import unittest
from unittest.mock import patch

import benchmark as b


class ReplayTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.cases, self.gold = b.load_cases()

    def test_numeric_filter(self):
        self.assertEqual(len(self.cases), 7)
        self.assertNotIn("FAKE_CANARY", json.dumps(self.cases))

    def test_batch_limit(self):
        budget = b.Budget()
        for _ in range(35):
            budget.reserve()
        self.assertLess(budget.spent, 0.25)
        with self.assertRaises(RuntimeError):
            budget.reserve()

    def test_model_citation_error_survives_validation(self):
        row = dict(final="pool exhaustion", raw="pool exhaustion", citations=["A", "D"])
        scored = b.score(row, self.gold["INC-001"])
        self.assertTrue(scored["correct"])
        self.assertFalse(scored["grounded"])

    def test_error_is_not_abstention(self):
        scored = b.score({"error": "TimeoutError"}, self.gold["S04"])
        self.assertFalse(scored["correct"])
        self.assertFalse(scored["abstained"])

    async def test_rag_has_no_labels(self):
        with patch.object(b.memory, "search", return_value=[dict(id="H01")]), \
             patch.object(b.llm, "complete", return_value=dict(
                 diagnosis="CPU saturation", citations=["A", "B"])) as model:
            row = await b.trial(self.cases["S04"], "rag", None)
        self.assertEqual(row["final"], "inconclusive")
        self.assertEqual(row["raw"], "CPU saturation")
        prompt, facts = model.call_args.args[:2]
        self.assertIn("H01", prompt)
        self.assertNotIn("S04", prompt)
        self.assertEqual(set(facts), {"A", "B"})

    async def test_graph_abstains_without_diagnosis(self):
        with patch.object(b.agent, "select", side_effect=[
                {"tool":"pool_metrics"}, {"tool":"http_metrics"}]):
            row = await b.trial(self.cases["S04"], "agent", None)
        self.assertIsNone(row["raw"])
        self.assertEqual(row["final"], "inconclusive")
        self.assertEqual(len(row["tools"]), 3)
        self.assertEqual(row["model_calls"], 2)

    def test_wrong_answer_is_false_diagnosis(self):
        result = b.score(dict(final="pool exhaustion"), self.gold["S04"])
        self.assertTrue(result["false_diagnosis"])
