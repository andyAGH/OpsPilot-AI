import unittest
from unittest.mock import AsyncMock, Mock

import agent
from investigation_graph import run

POOL = {"C": "active=10 idle=0 waiting=20 max=10"}
ERROR = {"D": "timeout"}
ANSWER = {"diagnosis": "pool exhaustion", "citations": ["C", "D"]}


class GraphTests(unittest.IsolatedAsyncioTestCase):
    async def investigate(self, selections, results, answer=ANSWER):
        self.choose = Mock(side_effect=[{"tool": name} for name in selections])
        self.call = AsyncMock(side_effect=results)
        self.diagnose = Mock(return_value=answer)
        return await run(self.call, agent.TOOLS, choose=self.choose, diagnose=self.diagnose, emit=Mock())

    async def test_early_exit_and_feedback(self):
        r = await self.investigate(["jdbc_errors", "pool_metrics"], [ERROR, POOL])
        self.assertEqual(r["diagnosis"], "pool exhaustion")
        self.assertEqual(self.choose.call_args_list[1].args[1], ERROR)
        self.assertEqual(self.call.await_count, 2)

    async def test_last_tool_is_automatic(self):
        r = await self.investigate(["http_metrics", "pool_metrics"], [{}, POOL, ERROR])
        self.assertEqual(r["tools"][-1], "jdbc_errors")
        self.assertEqual(self.choose.call_count, 2)

    async def test_missing_evidence(self):
        r = await self.investigate(["http_metrics", "pool_metrics"], [{}, POOL, {}])
        self.assertEqual(r["diagnosis"], "inconclusive")
        self.diagnose.assert_not_called()

    async def test_repeated_tool_denied(self):
        r = await self.investigate(["jdbc_errors"] * 2, [ERROR])
        self.assertEqual(r["diagnosis"], "inconclusive")
        self.call.assert_awaited_once()

    async def test_unknown_tool_denied(self):
        await self.investigate(["restart"], [])
        self.call.assert_not_awaited()

    async def test_contradiction(self):
        r = await self.investigate(["pool_metrics", "jdbc_errors"],
                                   [{"C": "active=1 idle=9 waiting=0 max=10"}, ERROR])
        self.assertEqual(r["diagnosis"], "inconclusive")

    async def test_timeout(self):
        r = await self.investigate(["pool_metrics"], [TimeoutError()])
        self.assertEqual(r["reason"], "TimeoutError")
        self.diagnose.assert_not_called()
