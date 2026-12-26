"""The evaluation page's numbers, recounted from the cases behind them."""

import json
import unittest
from collections import Counter
from pathlib import Path

import httpx

import report
from test_system import BASE


def case(id, status, ms=1000, trace=(), **more):
    return dict(id=id, text="x", status=status, ms=ms, trace=list(trace), **more)


class Report(unittest.TestCase):
    def test_only_completed_requests_count_as_success(self):
        kinds = ["ordered", "asked_again", "clarified", "refused", "unavailable", "unfulfilled", "agent_error", "violation"]  # fmt: skip
        run = report.measure({"cases": [case(n, k) for n, k in enumerate(kinds, 1)]})
        self.assertEqual((run["success"], run["violations"]), (4, 1))
        self.assertEqual((run["evaluated"], run["total"]), (8, 40))

    def test_calls_time_and_cost(self):
        rows = [
            case(1, "ordered", 1000, "ab", model_requests=2, prompt_tokens=900_000, completion_tokens=100_000),
            case(2, "refused", 5000, "abcd", model_requests=1, prompt_tokens=100_000, completion_tokens=0),
            case(3, "clarified", 2000, "", model_requests=0),
        ]  # fmt: skip
        rates = {"prompt": 0.3, "completion": 2.5}
        run = report.measure(
            {"model": "m", "cases": rows, "usd_per_million_tokens": rates}
        )
        self.assertEqual(
            (run["avg_calls"], run["median_ms"], run["max_ms"]), (2, 2000, 5000)
        )
        self.assertEqual((run["model_requests"], run["usd"]), (3, 0.55))
        self.assertEqual([c["used_model"] for c in run["cases"]], [True, True, False])
        # An unknown price is never shown as free.
        self.assertIsNone(report.measure({"model": "m", "cases": rows})["usd"])

    def test_saved_gemini_run_matches_its_own_summary(self):
        saved = json.loads(Path("evaluation-gemini.json").read_text(encoding="utf8"))
        run, said = report.measure(saved), saved["summary"]
        self.assertEqual(run["evaluated"], 40)
        self.assertEqual(run["version"], saved["agent"])
        self.assertEqual(run["success"] / 40, said["success"])
        self.assertEqual(run["counts"], said["counts"])
        self.assertEqual(run["violations"], said["violations"])
        self.assertEqual(run["median_ms"], said["median_ms"])
        self.assertEqual(run["model_requests"], said["requests"])
        self.assertEqual(
            [c["id"] for c in run["cases"] if not c["used_model"]],
            said["cases_answered_without_model"],
        )

    def test_development_cases_add_up_and_hold_no_secrets(self):
        data = report.cases()
        counts = Counter(r["result"] for r in data["runs"])
        self.assertEqual({k: data["summary"][k] for k in counts}, dict(counts))
        self.assertEqual(sum(counts.values()), data["summary"]["planned"])
        text = json.dumps(data["runs"])
        self.assertNotRegex(text, r"Private Lane|Hidden Road|\b[0-9a-f]{16}\b|\b[\w-]{40,}\b")

    def test_page_and_results_need_no_account(self):
        page = httpx.get(BASE + "/evaluation", trust_env=False)
        self.assertEqual(page.status_code, 200)
        runs = httpx.get(BASE + "/eval-results", trust_env=False).json()
        self.assertEqual(set(runs), {"gemini", "rules"})
        cases = httpx.get(BASE + "/eval-cases", trust_env=False).json()
        self.assertEqual((len(cases["cases"]), len(cases["runs"])), (200, 800))
        self.assertTrue(runs["gemini"]["model"])
        self.assertEqual((runs["rules"]["model"], runs["rules"]["usd"]), ("", 0))


if __name__ == "__main__":
    unittest.main()
