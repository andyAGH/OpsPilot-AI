"""Exercise the real SDK against a local mock transport. No live API calls."""
import json
import os
import unittest
from unittest.mock import patch, AsyncMock

import httpx
import openai
import agent
import llm
import investigation_graph
from openai_provider import CloudRun, ProviderError


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        env = patch.dict(os.environ, OPENAI_API_KEY="offline-test")
        env.start()
        self.addCleanup(env.stop)
        self.cloud = CloudRun()
        self.requests = []
        self.answers = []
        self.status = 200

        def handler(request):
            self.assertEqual(request.url.host, "api.openai.com")
            data = json.loads(request.content)
            self.requests.append(data)
            self.assertEqual(data["model"], "gpt-6.1-terra")
            self.assertEqual(data["reasoning"], {"effort": "none"})
            self.assertNotIn("temperature", data)
            self.assertFalse(data["store"])
            self.assertTrue(data["text"]["format"]["strict"])
            if self.status != 200:
                return httpx.Response(self.status, json={"error": {"message": "sensitive detail"}})
            return httpx.Response(200, json={
                "id": "resp_test", "object": "response", "status": "completed",
                "model": data["model"], "created_at": 1,
                "output": [{"type": "message", "role": "assistant", "id": "msg_test",
                            "status": "completed", "content": [{"type": "output_text",
                            "annotations": [], "text": json.dumps(self.answers.pop(0))}]}],
                "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}})

        def offline_client(**kwargs):
            kwargs["http_client"].close()
            kwargs["http_client"] = httpx.Client(transport=httpx.MockTransport(handler))
            return openai.OpenAI(**kwargs)

        mock = patch("openai_provider.OpenAI", side_effect=offline_client)
        mock.start()
        self.addCleanup(mock.stop)

    async def test_graph_and_history(self):
        self.answers = [{"tool":"http_metrics"}, {"tool":"pool_metrics"},
                        {"diagnosis":"pool exhaustion", "citations":["C","D"],
                         "next_check":"connection hold times"}, {"case_id":"H01"}]
        data = [{"A":"HTTP p95 6s"}, {"C":"active=10 idle=0 waiting=20 max=10"}, {"D":"timeout"}]
        history = [{"id":"H01", "hypothesis":"long transaction", "check":"inspect durations"}]
        token = llm.cloud_run.set(self.cloud)
        try:
            with patch("incident_memory.search", return_value=history):
                report = await investigation_graph.run(AsyncMock(side_effect=data), agent.TOOLS,
                    use_memory=True, emit=lambda _: None)
        finally:
            llm.cloud_run.reset(token)
        self.assertEqual(report["verified_citations"], ["C", "D"])
        self.assertEqual(report["historical_follow_up"]["source"], "H01")
        self.assertEqual(self.cloud.input_tokens, 40)
        self.assertEqual(self.cloud.output_tokens, 20)
        self.assertNotIn("http_metrics", self.requests[1]["text"]["format"]["schema"]["properties"]["tool"]["enum"])
        self.assertIsNone(llm.cloud_run.get())

    def test_denied_tool(self):
        self.answers = [{"tool":"restart"}]
        with self.assertRaises(ProviderError):
            self.cloud.complete("test", {"tools":agent.TOOLS}, "tool", 1)

    def test_failed_call_is_not_retried_or_echoed(self):
        self.status = 429
        with self.assertRaises(ProviderError) as error:
            self.cloud.complete("test", {"tools":agent.TOOLS}, "tool", 1)
        self.assertNotIn("sensitive detail", str(error.exception))
        self.assertEqual(len(self.requests), 1)

    def test_budget(self):
        self.cloud.calls = 4
        with self.assertRaises(ProviderError):
            self.cloud.complete("test", {"tools":agent.TOOLS}, "tool", 1)
        self.assertFalse(self.requests)

    def test_missing_key(self):
        with patch.dict(os.environ, OPENAI_API_KEY=""):
            with self.assertRaises(ProviderError):
                CloudRun()
