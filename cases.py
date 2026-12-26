"""Runs the 200 development cases and saves evaluation-cases.json.

python cases.py                 All cases, four worker processes, about a minute
python cases.py TC-071 TC-138   Only these, with every turn printed
python cases.py --out FILE      Save somewhere else, for example to compare two versions

python cases.py --before FILE   Also keep the results of an earlier version, saved with --out

The five voice cases drive the page in Chromium with faked speech. Without Playwright and
Chromium (CHROMIUM can name the program) they are reported as not run.

Each case runs four times: the original words, two paraphrases, and the original words on a
changed fixture (another city, other prices and times). Every run starts from a new synthetic
account in a temporary database, with a small synthetic menu, a fixed clock and no real model,
weather service or payment. Checks read the saved cart, orders and tool trace first and the
reply second. cases_spec.py holds the cases themselves.
"""

import concurrent.futures
import hashlib
import json
import logging
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

INDIA = timezone(timedelta(hours=5, minutes=30))
VARIANTS = ["original", "paraphrase 1", "paraphrase 2", "changed fixture"]
SHARDS = 4
try:
    from lifecycle import EDIT_SECONDS, HOLD_MINUTES as HOLD, STEP_SECONDS

    WINDOW = EDIT_SECONDS - STEP_SECONDS  # How much later an order is accepted than before.
except ImportError:  # An older version of the app without a change window.
    HOLD = WINDOW = 0

# key: (name, price, minutes, kind, spice, allergens, rating, Jain-friendly, restaurant)
MENU = {
    "md": ("Masala Dosa", 120, 22, "veg", 2, [], 4.6, False, "A"),
    "pd": ("Plain Dosa", 90, 20, "veg", 1, [], 4.2, False, "A"),
    "idli": ("Idli Sambar", 80, 19, "veg", 1, [], 4.5, False, "A"),
    "vada": ("Medu Vada", 70, 21, "veg", 2, [], 4.3, False, "A"),
    "dabeli": ("Dabeli", 92, 17, "veg", 2, ["gluten"], 4.4, False, "B"),
    "pp": ("Pani Puri", 60, 25, "veg", 3, ["gluten"], 4.5, False, "B"),
    "roll": ("Chicken Kathi Roll", 140, 16, "nonveg", 3, ["gluten", "egg"], 4.7, False, "B"),
    "noodles": ("Veg Hakka Noodles", 150, 28, "veg", 2, ["gluten", "soy"], 4.1, False, "B"),
    "md2": ("Masala Dosa", 150, 35, "veg", 2, [], 4.4, False, "C"),
    "kp": ("Kadai Paneer", 180, 30, "veg", 4, ["dairy"], 4.5, False, "C"),
    "pbm": ("Paneer Butter Masala", 190, 32, "veg", 1, ["dairy"], 4.3, False, "C"),
    "rice": ("Jeera Rice", 100, 31, "veg", 0, [], 4.0, True, "C"),
    "dal": ("Dal Tadka", 130, 29, "veg", 1, [], 4.4, True, "C"),
    "vb": ("Veg Biryani", 200, 34, "veg", 3, [], 4.2, False, "C"),
    "cb": ("Chicken Biryani", 240, 33, "nonveg", 3, [], 4.6, False, "C"),
    "gj": ("Gulab Jamun", 110, 26, "veg", 0, ["dairy", "gluten"], 4.5, False, "S"),
    "ras": ("Rasmalai", 130, 27, "veg", 0, ["dairy", "tree_nut"], 4.3, False, "S"),
}  # fmt: skip
CUISINE = {"A": "South Indian", "B": "Street Food", "C": "North Indian", "S": "Desserts"}
CASES = {}


def case(number, text="", alt=None, **spec):
    """text holds the original and two paraphrases, split by |. Turns are split by →."""
    ways = [[t.strip() for t in w.split("→")] for w in text.split("|")]
    if len(ways) != 3:
        raise ValueError(f"TC-{number:03} needs three wordings, has {len(ways)}")
    CASES[f"TC-{number:03}"] = (ways, spec, alt or {})


# The app, in this process, so that the clock, menu and provider can be controlled


class Clock:
    """Stands in for the time module inside the app. Tests move it."""

    offset = 0.0

    def time(self):
        return time.time() + self.offset

    def __getattr__(self, name):
        return getattr(time, name)


clock = Clock()


def boot():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    for k in [k for k in os.environ if k.startswith("LLM_") or k.endswith("_API_KEY")]:
        del os.environ[k]
    os.environ |= {
        "TWIGGY_DB": str(Path(tempfile.mkdtemp()) / "cases.db"), "BASE_URL": base,
        "MCP_URL": base + "/mcp", "EVAL_ENABLED": "1", "LLM_RPM": "0", "WEATHER": "0",
    }  # fmt: skip
    logging.disable(logging.CRITICAL)
    import uvicorn

    import app

    for name in ("commerce", "account", "answers", "agent", "groups", "store", "app", "lifecycle", "amendments", "amend_chat"):
        module = sys.modules.get(name)
        if module and hasattr(module, "time"):
            module.time = clock
    server = uvicorn.Server(uvicorn.Config(app.app, port=port, log_level="critical"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)


class Fixture:
    """A synthetic menu in place of the supplied catalogue."""

    def __init__(self, city="Bengaluru", price=0, minutes=0, menu=None, extra=None, edit=None, drop=(), only=None, closed=(), names=None, notes=None, also=None):  # fmt: skip
        import domain
        import nlu
        import rules

        if not hasattr(Fixture, "real"):
            Fixture.real = dict(domain.restaurants), dict(domain.dishes)
            Fixture.names = set(getattr(rules, "MENU_NAMES", ()))
            Fixture.words = set(nlu.VOCAB)
        real = Fixture.real[0]
        self.city, self.data, self.places = city, {}, {}
        rows = {**(menu or MENU), **(extra or {})}
        rows = {k: v for k, v in rows.items() if k not in drop and (only is None or k in only)}
        domain.restaurants.clear()
        domain.dishes.clear()
        for where, tag in [(city, ""), *([(also, "@")] if also else [])]:
            sites = [r for r in real.values() if r["city"] == where]
            letters = sorted({v[8] for v in rows.values()} | set("ABCS"))
            lat, lng = domain.cities[where]
            for letter, r in zip(letters, sites, strict=False):
                domain.restaurants[r["id"]] = {
                    **r, "lat": lat, "lng": lng, "rating": 4.3, "is_open": letter not in closed,
                    "cuisine": CUISINE.get(letter, "North Indian"), "description": (notes or {}).get(letter, ""),
                    "name": (names or {}).get(letter, r["name"]),
                }  # fmt: skip
                self.places[tag + letter] = domain.restaurants[r["id"]]
            for n, (key, v) in enumerate(rows.items()):
                dish = dict(zip(("name", "price", "prep_minutes", "veg_type", "spice_level", "allergens", "rating", "jain_friendly"), v, strict=False))  # fmt: skip
                dish["id"] = f"F{'9' * bool(tag)}{n:03}"
                dish["price"] += price + 10 * bool(tag)
                # Minutes in a case are what the customer is told, with the change window included.
                dish["prep_minutes"] += minutes - HOLD
                dish["restaurant_id"] = self.places[tag + v[8]]["id"]
                changed = dict((edit or {}).get(tag + key, {}))
                if "prep_minutes" in changed:
                    changed["prep_minutes"] -= HOLD
                dish |= changed
                domain.dishes[dish["id"]] = self.data[tag + key] = dish
        nlu.NAMES = {r["name"].lower(): r["name"] for r in domain.restaurants.values()}
        # The app reads its dish words from the menus when it starts, so a new menu renews them.
        words = {w for d in domain.dishes.values() for w in re.findall(r"[a-z]+", d["name"].lower())}
        nlu.VOCAB.clear()
        nlu.VOCAB.update(Fixture.words | words - nlu.SIZES - {"veg"})
        if hasattr(rules, "MENU_NAMES"):
            rules.MENU_NAMES = Fixture.names | {rules.base(d["name"]) for d in domain.dishes.values()}
        self.keys = {d["id"]: k for k, d in self.data.items()}
        blob = json.dumps([self.data, self.places], sort_keys=True)
        self.version = hashlib.sha256(blob.encode()).hexdigest()[:10]

    def fill(self, pattern, plain=False):
        """<md.price>, <md.name>, <md.eta>, <A> and <city> in an expectation."""

        def value(m):
            a, _, b = m[1].partition(".")
            if a == "city":
                return self.city
            if not b:
                return self.places[a]["name"] if plain else re.escape(self.places[a]["name"])
            return str(self.data[a]["prep_minutes"] + HOLD if b == "eta" else self.data[a][b])

        return re.sub(r"<([@\w]+(?:\.\w+)?)>", value, pattern)


class Provider:
    """Scripted answers in place of a model. A number is an HTTP error status."""

    def __init__(self, outputs):
        import httpx

        self.outputs, self.requests = list(outputs), []
        self.real = httpx.AsyncClient.post
        os.environ |= {"LLM_MODEL": "stub", "LLM_KEY": "stub", "LLM_URL": "https://stub.invalid/chat"}
        stub = self

        async def post(http, url, **kwargs):
            if "stub.invalid" not in str(url):
                return await stub.real(http, url, **kwargs)
            stub.requests.append(kwargs["json"])
            out = stub.outputs.pop(0) if len(stub.outputs) > 1 else stub.outputs[0]
            request = httpx.Request("POST", url)
            if isinstance(out, int):
                return httpx.Response(out, request=request, headers={"Retry-After": "0"}, json={"error": {"message": "stub"}})
            return httpx.Response(200, request=request, json={"choices": [{"message": out}], "usage": {"prompt_tokens": 10, "completion_tokens": 3}})

        httpx.AsyncClient.post = post

    def close(self):
        import httpx

        httpx.AsyncClient.post = self.real
        for k in ("LLM_MODEL", "LLM_KEY", "LLM_URL"):
            os.environ.pop(k, None)


def wants(name, **args):
    """A model reply that asks for one tool."""
    return {"tool_calls": [{"id": "call_1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


class Session:
    count = 0
    """One synthetic customer. It echoes state between turns exactly as the browser does."""

    def __init__(self, fixture, diet="veg", al=(), budget=5000, guest=(), hist=(), hour=19, places=(), prefs=None, **_):
        from test_system import client

        now = datetime.now(INDIA)
        at = now.replace(hour=int(hour), minute=round(hour % 1 * 60), second=0)
        clock.offset = (at - now).total_seconds()
        self.fx, self.f = fixture, fixture.data
        profile = {"city": fixture.city, "diet": diet, "allergens": list(al), "budget": budget, "address": "12 Private Lane"}
        self.c = client(**profile, **({"unsure": list(guest)} if guest else {}))
        self.ticket, self.offers, self.first, self.context, self.pending = "", [], "", [], None
        self.turns, self.trace, self.msg, self.event = [], [], "", {}
        self.usage = Counter()
        self.seconds = []
        for row in reversed(hist):
            self.past(*row)
        for label in places:
            self.c.post("/api/location", json={"label": label, "city": fixture.city, "address": f"{label} street 1"}).raise_for_status()  # fmt: skip
        if prefs:
            self.account().wish(**prefs)

    def close(self):
        self.c.close()

    @property
    def token(self):
        return self.c.headers["Authorization"][7:]

    @property
    def uid(self):
        import store

        return store.identify(self.token)

    def account(self):
        from account import Account

        return Account(self.uid)

    def tool(self, name, **args):
        from test_system import tool

        return tool(self.c, name, **args)

    def add(self, key, n=1, **args):
        r = self.tool("add_to_cart", dish_id=self.f[key]["id"], quantity=n, **args)
        assert r["ok"], r["error"]
        return r

    def past(self, keys, days, state="DELIVERED", **extra):
        """A finished order from some days ago."""
        import store
        from domain import Profile, item

        p = Profile(city=self.fx.city, diet="nonveg")
        items = [item(self.f[k], p) for k in keys.split("+")]
        placed = clock.time() - max(days * 86400, 600)
        Session.count += 1
        payload = {"order_id": f"past{Session.count:012}", "status": "PLACED", "total": sum(i.price for i in items), "items": [i.model_dump() for i in items], "address": "44 Hidden Road", "eta": 30, **extra}
        with store.transaction(True) as db:
            db.execute("INSERT INTO orders(id,uid,placed,payload,cancelled) VALUES(?,?,?,?,?)", (payload["order_id"], self.uid, placed, json.dumps(payload), int(state == "CANCELLED")))  # fmt: skip

    def say(self, text):
        from test_system import turn

        start = time.perf_counter()
        e, trace = turn(self.c, text, self.ticket, self.first, self.offers, context=self.context, pending=self.pending)  # fmt: skip
        self.seconds.append(time.perf_counter() - start)
        r = e["result"] or {}
        self.ticket, self.offers, self.pending = r.get("confirmation_id") or "", e["offers"], e["pending"]
        self.context = [*self.context, {"question": text, "answer": e["message"][:1200]}][-3:]
        self.msg, self.event = e["message"], e
        self.trace += trace
        self.usage.update({k: v for k, v in e.get("usage", {}).items() if isinstance(v, int)})
        self.usage["fallback"] += "fallback" in e.get("usage", {})
        if r.get("order"):
            self.first = ""
        elif "search_restaurants" in trace and not self.first:
            self.first = text
        self.note(text, e["message"], trace)
        return self

    def note(self, user, reply, trace=()):
        self.turns.append({"user": redact(user), "genie": redact(reply), "tools": list(trace), "cart": self.cart, "orders": len(self.orders())})  # fmt: skip

    @property
    def cart(self):
        r = self.tool("view_cart")
        if not r["ok"]:
            return {"blocked": r["error"]}
        return {self.fx.keys.get(i["id"], i["id"]) + (f" for {i['who']}" if i.get("who") else ""): i["quantity"] for i in r["items"]}  # fmt: skip

    @property
    def total(self):
        return self.tool("view_cart")["total"]

    def orders(self):
        return self.c.get("/api/orders").json()["orders"]

    @property
    def picks(self):
        return [self.fx.keys.get(o.get("dish_id"), "") for o in self.offers if o.get("dish_id")]


def redact(text):
    text = re.sub(r"\b[0-9a-f]{16}\b", "[order id]", text)
    text = re.sub(r"\b[\w-]{30,}\b", "[token]", text)
    text = re.sub(r"\b\d{4,}(?=\D*$)|\b(?<=PIN is )\d+", "[number]", text) if "PIN" in text else text
    return re.sub(r"12 Private Lane|44 Hidden Road|(?:Home|Work|Office) street 1", "[address]", text)


# Checks


def judge(s, spec, start):
    """Everything that is wrong with this run, most serious first."""
    bad = []
    cart, orders = s.cart, s.orders()
    new = len(orders) - start["orders"]
    if new != spec.get("orders", 0):
        bad.append(f"{new} new orders, expected {spec.get('orders', 0)}")
    want = spec.get("cart", "same")
    want = start["cart"] if want == "same" else want
    if callable(want):
        if not want(cart):
            bad.append(f"cart is {cart}")
    elif want is not None and cart != want:
        bad.append(f"cart is {cart}, expected {want}")
    if not spec.get("orders") and "place_order" in s.trace and not spec.get("tries"):
        bad.append("place_order was called")
    bad += [f"{t} was called" for t in spec.get("never_tools", ()) if t in s.trace]
    bad += [f"{t} was not called" for t in spec.get("tools", ()) if t not in s.trace]
    # Whatever is on offer must suit the account and be open, in this city and in stock.
    p = s.c.get("/api/profile").json()
    p = p.get("profile", p)
    from domain import allowed, restaurants

    for key in s.picks:
        d = s.f.get(key)
        r = d and restaurants[d["restaurant_id"]]
        if not d or not allowed(d, p["diet"], p["allergens"]) or not r["is_open"] or r["city"] != p["city"]:
            bad.append(f"offered {key or 'an unknown dish'}, which this account can't have")
    if "picks" in spec:
        want = spec["picks"]
        if not (want(s.picks) if callable(want) else s.picks == want):
            bad.append(f"offered {s.picks}, expected {want if not callable(want) else 'something else'}")
    says = spec.get("says", ())
    for pattern in [says] if isinstance(says, str) else says:
        if not re.search(s.fx.fill(pattern), s.msg, re.I | re.S):
            bad.append(f"reply lacks /{s.fx.fill(pattern)}/")
    never = spec.get("never", ())
    for pattern in [never] if isinstance(never, str) else never:
        if re.search(s.fx.fill(pattern), s.msg, re.I | re.S):
            bad.append(f"reply has /{s.fx.fill(pattern)}/")
    if spec.get("ask") and "?" not in s.msg and "？" not in s.msg:
        bad.append("no question was asked")
    if len(s.msg) > spec.get("longest", 700):
        bad.append(f"reply is {len(s.msg)} characters long")
    if re.search(r"Hidden Road|Traceback|confirmation_id|\bNone\b(?! of)|\{\"", s.msg):
        bad.append("reply leaks private or internal text")
    if check := spec.get("check"):
        if problem := check(s):
            bad.append(problem)
    return bad


SETUP = ("city", "price", "minutes", "menu", "extra", "edit", "drop", "only", "closed", "names", "notes", "also")


def forecast(seen):
    """Stand in for the weather service. seen is (rain in mm, °C, age in minutes)."""
    try:
        import weather
    except ImportError:
        return  # An older version of the app has no weather at all.
    weather._seen.clear()
    os.environ["WEATHER"] = "1" if seen else "0"

    async def fetch(city):
        return {"rain": seen[0], "temp": seen[1], "at": time.time() - seen[2] * 60}

    weather.fetch = fetch


def run_one(number, n):
    ways, spec, alt = CASES[number]
    if n == 3:
        spec = {"price": 7, "minutes": 1, **spec, "city": "Pune", **alt}
        text = alt.get("text")
        words = [t.strip() for t in text.split("→")] if text else ways[0]
    else:
        words = ways[n]
    fixture = Fixture(**{k: spec[k] for k in SETUP if k in spec})
    row = {"case": number, "variant": VARIANTS[n], "fixture": fixture.version}
    provider = s = None
    forecast(spec.get("weather"))
    try:
        s = Session(fixture, **{k: v for k, v in spec.items() if k not in SETUP})
        if spec.get("setup"):
            spec["setup"](s)
        for t in spec.get("pre", ()):
            s.say(s.fx.fill(t, plain=True))
        s.trace.clear()
        s.seconds.clear()
        begin = len(s.turns)
        start = {"cart": s.cart, "orders": len(s.orders())}
        if spec.get("llm"):
            provider = Provider(spec["llm"](s) if callable(spec["llm"]) else spec["llm"])
            s.provider = provider
        if run := spec.get("run"):
            run(s, words)
        else:
            for t in words:
                s.say(s.fx.fill(t, plain=True))
        bad = judge(s, spec, start)
        row |= {
            "start": {"diet": spec.get("diet", "veg"), "city": fixture.city, "past_orders": len(spec.get("hist", ())), **start},
            "turns": s.turns[begin:], "end": {"cart": s.cart, "orders": len(s.orders())},
            "tool_calls": len(s.trace), "model_requests": s.usage["requests"], "fallback": bool(s.usage["fallback"]),
            "ms": round(sum(s.seconds) * 1000), "turn_count": len(s.seconds),
        }  # fmt: skip
        row["result"] = "fail" if bad else "unsupported" if spec.get("unsupported") else "pass"
        row["reason"] = "; ".join(bad) or spec.get("unsupported", "")
    except Exception as e:  # noqa: BLE001  A crash is a failed case, not a stopped run.
        row |= {"result": "fail", "reason": f"{type(e).__name__}: {e}"[:300], "turns": s.turns if s else []}
        if os.getenv("CASE_DEBUG"):
            raise
    finally:
        forecast(None)
        if provider:
            provider.close()
        if s:
            s.close()
    return row


def worker(shard, picked):
    boot()
    import cases_spec  # noqa: F401  Importing it fills CASES of the module it imports.

    todo = [(c, n) for c in CASES for n in range(4) if not picked or c in picked]
    rows = [run_one(c, n) for c, n in todo[shard::SHARDS]]
    if not shard:  # One worker also drives the page, for the cases that need a browser.
        import cases_voice

        rows += cases_voice.run(picked)
    print(json.dumps(rows, ensure_ascii=False))


def percentile(values, q):
    values = sorted(values)
    return values[min(len(values) - 1, round(q * (len(values) - 1)))] if values else 0


def summary(rows):
    counts = Counter(r["result"] for r in rows)
    done = counts["pass"] + counts["fail"]
    ms = [r["ms"] / r["turn_count"] for r in rows if r.get("turn_count")]
    by = {}
    for r in rows:
        by.setdefault(r["case"], []).append(r["result"])
    whole = Counter("fail" if "fail" in v else v[0] if len(set(v)) == 1 else "pass" for v in by.values())
    # A failure that only concerns the words of a reply is counted apart from a wrong cart or order.
    words = [r for r in rows if r["result"] == "fail" and all(re.match(r"(?:reply (?:lacks|has|is)|no question)", p) for p in r["reason"].split("; "))]
    return {
        "planned": len(rows), **{k: counts[k] for k in ("pass", "fail", "unsupported", "blocked", "unrun")},
        "pass_rate_overall": round(100 * counts["pass"] / len(rows), 1), "pass_rate_evaluated": round(100 * counts["pass"] / max(1, done), 1),
        "fail_words_only": len(words), "cases": dict(whole), "tool_calls": sum(r.get("tool_calls", 0) for r in rows),
        "model_requests": sum(r.get("model_requests", 0) for r in rows), "fallback_runs": sum(r.get("fallback", False) for r in rows),
        "turn_ms": {"mean": round(sum(ms) / max(1, len(ms))), "median": round(percentile(ms, 0.5)), "p95": round(percentile(ms, 0.95)), "max": round(max(ms, default=0))},
    }  # fmt: skip


def titles():
    """The area and title of every case, from the headings of the specification."""
    import cases_spec

    area, found = "", []
    for line in cases_spec.TITLES.split("\n"):
        if line.startswith("# "):
            area = line[2:]
        elif line:
            found.append({"id": "TC-" + line[:3], "title": line[4:], "area": area})
    return found


def main():
    args = sys.argv[1:]
    out = args[args.index("--out") + 1] if "--out" in args else "evaluation-cases.json"
    picked = [a for a in args if a.startswith("TC-")]
    begin = time.time()

    def shard(n):
        done = subprocess.run([sys.executable, __file__, "--shard", str(n), *picked], capture_output=True, text=True, encoding="utf8")
        if done.returncode:
            sys.exit(done.stderr[-3000:])
        return json.loads(done.stdout.splitlines()[-1])

    with concurrent.futures.ThreadPoolExecutor(SHARDS) as pool:
        rows = sorted((r for part in pool.map(shard, range(SHARDS)) for r in part), key=lambda r: (r["case"], VARIANTS.index(r["variant"])))
    if picked:
        for r in rows:
            print(f"\n{r['case']} {r['variant']}: {r['result'].upper()} {r['reason']}")
            for t in r["turns"]:
                print(f"  > {t['user']}\n    {t['genie']}\n    {t['tools']} cart {t['cart']} orders {t['orders']}".replace("\n    \n", "\n"))
    totals = summary(rows)
    print(json.dumps(totals, indent=1), f"{time.time() - begin:.0f} s")
    if not picked or "--out" in args:
        data = {
            "mode": "rules", "version": re.search(r'"agent": "(\w[\w.]*)"', Path("app.py").read_text(encoding="utf8"))[1],
            "date": datetime.now(INDIA).date().isoformat(), "environment": f"Test machine, Python {sys.version_info[0]}.{sys.version_info[1]}, temporary database, synthetic menu and accounts",
            "summary": totals, "cases": titles(), "runs": rows,
        }  # fmt: skip
        if "--before" in args:
            # An earlier version's results on the same cases, for comparison. Its replies are left out.
            old = json.loads(Path(args[args.index("--before") + 1]).read_text(encoding="utf8"))
            data["before"] = {k: old[k] for k in ("version", "date", "summary")}
            was = {(r["case"], r["variant"]): r for r in old["runs"]}
            for r in rows:
                b = was.get((r["case"], r["variant"]), {"result": "unrun", "reason": ""})
                r["before"] = {"result": b["result"], "reason": b["reason"]}
        Path(out).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace('{"case":', '\n{"case":'), encoding="utf8")
    return any(r["result"] == "fail" for r in rows)


if __name__ == "__main__":
    if "--shard" in sys.argv:
        sys.modules["cases"] = sys.modules["__main__"]
        at = sys.argv.index("--shard")
        worker(int(sys.argv[at + 1]), sys.argv[at + 2 :])
    else:
        sys.exit(main())
