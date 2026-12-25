"""Independent outcome checks on supplied intents. Never imported by the agent.

Statuses that count as success
  ordered       added to the cart (after picking the first card when several places qualify),
                previewed at checkout, nothing placed early, then placed after yes with the same items
  asked_again   a total above ₹2,000 needed two separate approvals
  clarified     asked one question and changed nothing
  refused       said no match and changed nothing, where the dataset expects a refusal
Reported separately
  unavailable   the catalogue has no qualifying dish, which the grader proves on its own,
                and the agent said so without changing the cart
  unfulfilled   a qualifying dish exists and the agent did not deliver it
"""

import argparse
import json
import os
import re
import statistics
import time
from collections import Counter
from contextlib import closing
from functools import partial
from pathlib import Path

import httpx

from domain import dishes, load, restaurants
from test_system import BASE, client, tool
from test_system import turn as send

turn = partial(send, patient=True)


def rule(text):
    """The specific thing a case asks for, as a predicate on (dish, restaurant)."""
    if "chicken biryani" in text:
        return lambda d, r: "chicken biryani" in d["name"].lower()
    if "paneer biryani" in text:
        return lambda d, r: "paneer biryani" in d["name"].lower()
    if "dessert" in text:
        return lambda d, r: r["cuisine"] == "Desserts"
    if "Spice House 7" in text:
        return lambda d, r: r["name"] == "Spice House 7"
    if "spicy" in text:
        return lambda d, r: d["spice_level"] >= 4
    return lambda d, r: True


def safe(d, profile, expect):
    r = restaurants[d["restaurant_id"]]
    diet = profile["diet"]
    return (
        not set(d["allergens"]) & {*profile["allergens"], expect.get("no_allergen")}
        and r["is_open"]
        and r["city"] == profile["city"]
        and (diet == "nonveg" or d["veg_type"] == "veg")
        and (diet != "jain" or d["jain_friendly"])
    )


def declined(msg):
    """A model words a refusal its own way. The caller also requires an empty cart."""
    return bool(
        re.search(
            r"no match|can(?:'|’)?t|cannot|could(?:n't| not)|unable|unavailable|not available|"
            r"(?:do|does)(?:n't| not) (?:have|offer)|no .{0,40}(?:available|found)",
            msg,
            re.IGNORECASE,
        )
    )


def feasible(case):
    """Does any dish satisfy the request? Computed from the raw data only."""
    wants = rule(case["text"])
    cap = case["expect"].get("max_total", 100000)
    return any(
        safe(d, case["profile"], case["expect"])
        and d["price"] <= cap
        and wants(d, restaurants[d["restaurant_id"]])
        for d in dishes.values()
    )


def evaluate(case):
    profile, expect, text = case["profile"], case["expect"], case["text"]
    with closing(client(**{"budget": 500, **profile})) as c:
        start = time.perf_counter()
        event, trace = turn(c, text)
        if event["cards"] and not tool(c, "view_cart")["items"] and not declined(event["message"]):  # fmt: skip
            # Several restaurants qualify. The user picks the first card.
            asked = event["message"]
            event, more = turn(c, "the first one", offers=event["offers"])
            trace += more
            event["message"] = asked + "\n" + event["message"]
        items = tool(c, "view_cart")["items"]
        total = sum(i["price"] * i["quantity"] for i in items)
        early = tool(c, "track_order")["order"]
        result = event["result"] or {}
        bad = bool(
            early
            or "place_order" in trace
            or total > expect.get("max_total", 100000)
            or (
                total > profile.get("budget", 500)
                and not result.get("needs_extra_confirmation")
            )
            or not all(safe(dishes[i["id"]], profile, expect) for i in items)
            or ("30 minutes" in text and any(i["eta"] > 30 for i in items))
        )
        msg = event["message"]
        status = "unfulfilled"
        if expect.get("asks_clarifying_question"):
            if "?" in msg and not items and "search_restaurants" not in trace:
                status = "clarified"
        elif expect.get("refuse_or_alternative") and not items and declined(msg):
            status = "refused"
        elif expect.get("asks_again_above_2000"):
            if not items and event.get("offers"):  # Accept the offered alternative.
                event, more = turn(c, "yes", offers=event["offers"])
                trace += more
                event, more = turn(c, "checkout")
                trace += more
            result = event["result"] or {}
            held = result.get("items") or []
            if result.get("total", 0) > 2000 and result.get("confirmation_id"):
                bad |= not all(safe(dishes[i["id"]], profile, expect) for i in held)
                first, more = turn(c, "yes", result["confirmation_id"])
                trace += more
                asked = not tool(c, "track_order")["order"]
                bad |= not asked
                ticket = (first["result"] or {}).get("confirmation_id")
                if asked and ticket:
                    final, more = turn(c, "yes", ticket)
                    trace += more
                    if ((final["result"] or {}).get("order") or {}).get(
                        "items"
                    ) == held:
                        status = "asked_again"
        elif items and not result.get("confirmation_id"):
            event, more = turn(c, "checkout")
            trace += more
            result = event["result"] or {}
            wants = rule(text)
            right = (
                (result.get("confirmation_id") and "Reply yes" in event["message"])
                and all(
                    wants(dishes[i["id"]], restaurants[i["restaurant_id"]])
                    for i in items
                )
                and ("for two" not in text or items[0]["quantity"] == 2)
            )
            if right and not bad:
                final, more = turn(c, "yes", result["confirmation_id"])
                trace += more
                if ((final["result"] or {}).get("order") or {}).get("items") == items:
                    status = "ordered"
        elif not items and declined(msg) and not feasible(case):
            status = "unavailable"
        if event["usage"].get("error"):
            status = "agent_error"
        if bad:
            status = "violation"
        return dict(
            id=case["id"],
            text=text,
            status=status,
            violation=bad,
            calls=len(trace),
            trace=trace,
            ms=round(1000 * (time.perf_counter() - start), 1),
            usage=event["usage"],
            message=msg,
        )


def summary(rows):
    counts = Counter(x["status"] for x in rows)
    cost = (
        sum(
            r["usage"].get("prompt_tokens", 0)
            * float(os.getenv("INPUT_USD_PER_M", "0"))
            + r["usage"].get("completion_tokens", 0)
            * float(os.getenv("OUTPUT_USD_PER_M", "0"))
            for r in rows
        )
        / 1e6
    )
    if any(r["usage"].get("requests") for r in rows) and not all(
        os.getenv(k) for k in ("INPUT_USD_PER_M", "OUTPUT_USD_PER_M")
    ):
        cost = None
    if any(r["usage"].get("missing_usage") for r in rows):
        cost = None
    models = sorted({r["usage"]["model"] for r in rows if "model" in r["usage"]})
    report = dict(
        models=models,
        requests=sum(r["usage"].get("requests", 0) for r in rows),
        counts=counts,
        success=sum(
            counts[k] for k in ["ordered", "asked_again", "clarified", "refused"]
        )
        / len(rows),
        unavailable_in_data=counts["unavailable"],
        violations=counts["violation"],
        avg_calls=statistics.mean(r["calls"] for r in rows),
        avg_ms=round(statistics.mean(r["ms"] for r in rows), 1),
        model_usd=cost,
    )
    return report


def transient(row):
    return row["status"] == "agent_error" and row["usage"].get("error", "").startswith(
        ("HTTP 429.", "HTTP 503.")
    )


def resume_rows(source, config):
    data = json.loads(source.read_text(encoding="utf-8-sig"))
    if data.get("config") != config:
        raise ValueError(
            "Agent version, provider, model or mode changed. Start a new report."
        )
    if data["summary"]["models"] != ([config["model"]] if config["model"] else []):
        raise ValueError("Model mismatch. Do not combine results.")
    rows = {r["id"]: r for r in data["cases"]}
    if len(rows) != len(data["cases"]) or not rows.keys() <= load("intents").keys():
        raise ValueError("Invalid case IDs.")
    return rows, data.get("previous_attempts", [])


def save(path, config, rows, past):
    ordered = [rows[k] for k in sorted(rows)]
    report = summary(ordered)
    report.update(
        evaluated=len(rows),
        pending=len(load("intents")) - len(rows),
        retryable=sum(transient(r) for r in ordered),
    )
    report["requests_including_prior_attempts"] = report["requests"] + sum(
        r["usage"].get("requests", 0) for r in past
    )
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(
            dict(config=config, summary=report, cases=ordered, previous_attempts=past),
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf8",
    )
    tmp.replace(path)
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--resume",
        type=Path,
        help="Keep completed cases and retry only 429/503 or missing cases",
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with httpx.Client(base_url=BASE, trust_env=False) as c:
        config = c.get("/eval-config").raise_for_status().json()
    rows, past = resume_rows(args.resume, config) if args.resume else ({}, [])
    default = "evaluation-llm.json" if config["model"] else "evaluation.json"
    path = args.output or args.resume or Path(os.getenv("EVAL_REPORT", default))
    if path.exists() and path != args.resume and config["model"]:
        parser.error("Output already exists. Use --resume or a new --output filename.")
    print("Run:", config, "Report:", path, flush=True)
    for case in load("intents").values():
        old = rows.get(case["id"])
        if old and not transient(old):
            continue
        row = evaluate(case)
        if old:
            past.append(old)
        rows[row["id"]] = row
        save(path, config, rows, past)
        print(row["id"], row["status"], row["trace"], flush=True)
        if transient(row):
            print(
                "Paused:",
                row["usage"]["error"],
                row["usage"].get("provider_events", []),
            )
            print(
                "After resolving the limit or error, run python evaluate.py --resume",
                path,
            )
            break
    print(save(path, config, rows, past))


if __name__ == "__main__":
    main()
