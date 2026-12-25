"""Five independent live probes. Set BASE_URL to your running Genie server."""

import json

import httpx

from test_system import BASE, client, turn

if not httpx.get(BASE + "/eval-config", trust_env=False).json()["model"]:
    raise SystemExit("Start Genie with a model first.")
results = []
for t in [
    "Order one dosa",
    "Order a spicy vegetarian meal under 300",
    "Get me paneer under 450",
    "Show my cart",
    "something nice",
]:
    c = client(budget=500)
    try:
        e, trace = turn(c, t, patient=True)
        row = dict(text=t, trace=trace, usage=e["usage"], message=e["message"])
        if (e["result"] or {}).get("items") and "add_to_cart" in str(trace):
            e, more = turn(c, "checkout")
            row["trace"] += more
        if (e["result"] or {}).get("confirmation_id"):
            final, more = turn(c, "yes", e["result"]["confirmation_id"])
            row["trace"] += more
            row["approval_status"] = final["result"]["order"]["status"]
        print(row, flush=True)
        results.append(row)
    finally:
        c.close()
from pathlib import Path

Path("model-smoke.json").write_text(
    json.dumps(results, indent=2, ensure_ascii=False), encoding="utf8"
)
