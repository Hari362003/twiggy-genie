"""The evaluation page's numbers. Every figure is counted from the saved cases."""

import json
import statistics
from collections import Counter
from pathlib import Path

from domain import load

RUNS = {"gemini": "evaluation-gemini.json", "rules": "evaluation.json"}
SUCCESS = {"ordered", "asked_again", "clarified", "refused"}


def cost(cases, rates):
    """What the tokens cost at the provider's paid rates, or None without rates."""
    if not rates:
        return None
    used = {k: sum(c.get(k + "_tokens", 0) for c in cases) for k in rates}
    return round(sum(used[k] * rates[k] for k in rates) / 1e6, 4)


def measure(data):
    """One run, on its own. Runs are never added together."""
    asked, cases = load("intents"), data["cases"]
    counts = Counter(c["status"] for c in cases)
    times = [c["ms"] for c in cases]
    model = data.get("model", "")
    return {
        "model": model,
        "version": data.get("config", data).get("agent", "unknown"),
        "date": data.get("date"),
        "total": len(asked),
        "evaluated": len(cases),
        "success": sum(counts[s] for s in SUCCESS),
        "violations": counts["violation"],
        "counts": counts,
        "avg_calls": round(statistics.mean(len(c["trace"]) for c in cases), 1),
        "median_ms": round(statistics.median(times)),
        "max_ms": round(max(times)),
        "model_requests": sum(c.get("model_requests", 0) for c in cases),
        "usd": cost(cases, data.get("usd_per_million_tokens")) if model else 0,
        "cases": [
            {
                "id": c["id"],
                "text": c["text"],
                "city": asked[c["id"]]["profile"]["city"],
                "diet": asked[c["id"]]["profile"]["diet"],
                "allergens": asked[c["id"]]["profile"]["allergens"],
                "status": c["status"],
                "calls": len(c["trace"]),
                "ms": round(c["ms"]),
                "used_model": c.get("model_requests", 0) > 0,
            }
            for c in cases
        ],
    }


def cases():
    """The 200 development cases, with the replay of every run. Kept apart from the scores above."""
    file = Path("evaluation-cases.json")
    return json.loads(file.read_text(encoding="utf8")) if file.exists() else {}


def runs():
    """The saved runs by name. A report that is not there is left out."""
    return {
        name: measure(json.loads(Path(file).read_text(encoding="utf8")))
        for name, file in RUNS.items()
        if Path(file).exists()
    }
