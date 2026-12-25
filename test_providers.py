import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

import evaluate
import planner
import providers
import quota
import run


class Providers(unittest.IsolatedAsyncioTestCase):
    def test_key_isolation(self):
        for mode in [
            "custom",
            "groq",
            "deepseek",
            "openrouter",
            "mistral",
            "anthropic",
            "gemini",
            "openai",
        ]:
            args = ["run.py", mode, "--model", "gemini-test"]
            if mode == "custom":
                args += ["--endpoint", "https://example.invalid/v1/chat/completions"]
            with (
                patch.dict(
                    os.environ,
                    {"LLM_KEY": "other", mode.upper() + "_API_KEY": "test-only"},
                ),
                patch("sys.argv", args),
                patch("run.uvicorn.run"),
            ):
                run.main()
                self.assertEqual(os.environ["LLM_KEY"], "test-only")
        for url in [
            "http://example.net",
            "https://user:pass@example.net",
            "https://example.net?key=x",
        ]:
            with self.assertRaises(ValueError):
                providers.checked_url(url)

    def test_native_messages(self):
        data = {
            "content": [
                {"type": "tool_use", "name": "view_cart", "id": "a", "input": {}}
            ],
            "usage": {"input_tokens": 10, "output_tokens": 1},
        }
        msg = providers.decode(providers.ANTHROPIC, data)["choices"][0]["message"]
        msg["role"] = "assistant"
        hdr, body = providers.encode(
            providers.ANTHROPIC,
            "dummy",
            dict(
                model="test",
                messages=[msg, {"role": "tool", "tool_call_id": "a", "content": "{}"}],
            ),
        )
        self.assertEqual(hdr["x-api-key"], "dummy")
        self.assertEqual(body["messages"][-1]["content"][0]["tool_use_id"], "a")

    async def test_backoff(self):
        for status in [429, 503]:
            failed = httpx.Response(
                status, json={"error": {"details": [{"retryDelay": "3.5s"}]}}
            )
            http = AsyncMock()
            http.post.side_effect = [failed, httpx.Response(200)]
            usage = {}
            with patch("quota.asyncio.sleep", new_callable=AsyncMock) as sleep:
                result = await quota.Gate().post(
                    http, "https://example.invalid", {}, {}, usage
                )
                self.assertGreater(sleep.await_args.args[0], 3)
            self.assertEqual(usage["requests"], 2)
            self.assertEqual(result.status_code, 200)

    async def test_daily(self):
        http = AsyncMock()
        http.post.return_value = httpx.Response(
            429,
            json={
                "error": {
                    "message": "RequestsPerDay",
                    "details": [{"retryDelay": "12s"}],
                }
            },
        )
        result = await quota.Gate().post(http, "https://example.invalid", {}, {}, {})
        self.assertEqual(result.status_code, 429)
        self.assertEqual(http.post.await_count, 1)

    async def test_pacing_allows_a_burst_then_waits(self):
        g = quota.Gate()
        http = AsyncMock()
        http.post.return_value = httpx.Response(200)
        with (
            patch.dict(os.environ, {"LLM_RPM": "4"}),
            patch("quota.asyncio.sleep", new_callable=AsyncMock) as sleep,
        ):
            for _ in range(4):
                await g.post(http, "url", {}, {}, {})
            sleep.assert_not_awaited()
            with self.assertRaises(quota.Busy):  # A live chat goes to the backup.
                await g.post(http, "url", {}, {}, {})
            await g.post(http, "url", {}, {}, {"patient": True})
            self.assertGreater(sleep.await_args.args[0], 55)
        self.assertEqual(http.post.await_count, 5)

    def test_baseline_ignores_stored_keys(self):
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "stored"}),
            patch("sys.argv", ["run.py", "baseline"]),
            patch("run.uvicorn.run"),
        ):
            run.main()
            self.assertIsNone(planner.config())

    def test_anthropic_replays_one_call(self):
        call = {"type": "tool_use", "name": "view_cart", "id": "a", "input": {}}
        data = {"content": [call, {**call, "id": "b"}]}
        msg = providers.decode(providers.ANTHROPIC, data)["choices"][0]["message"]
        self.assertEqual(msg["tool_calls"][0]["original_blocks"], [call])

    def test_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "prior.json"
            config = {"provider": "gemini", "model": "gemini-test"}
            rows = {
                i: dict(
                    id=i,
                    usage={"model": "gemini-test", "error": e},
                    status="agent_error",
                    calls=0,
                    ms=1,
                )
                for i, e in enumerate(
                    ["HTTP 429. Check", "HTTP 503. Check", "Tool limit reached."], 1
                )
            }
            evaluate.save(file, config, rows, [])
            saved, _ = evaluate.resume_rows(file, config)
            self.assertEqual(
                [k for k, r in saved.items() if evaluate.transient(r)], [1, 2]
            )
            with self.assertRaises(ValueError):
                evaluate.resume_rows(file, dict(config, provider="other"))
            with self.assertRaises(ValueError):  # A report from an older agent.
                evaluate.resume_rows(file, dict(config, agent="v5"))
