"""Cards, several carts, people, places and the demo payment, judged by saved state."""

import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import nlu
import places
from domain import Profile, allowed, dishes, restaurants, together
from test_language import rpc
from test_safety import Chat
from test_system import client, tool


class Base(unittest.TestCase):
    def chat(self, **profile):
        chat = Chat(**profile)
        self.addCleanup(chat.c.close)
        return chat

    def carts(self, chat):
        """{number: (people, dish names)} for carts that hold food."""
        rows = chat.c.get("/api/carts").json()["carts"]
        return {
            r["number"]: (r["people"], [i["name"] for i in r["items"]])
            for r in rows
            if r["items"]
        }

    def people(self, chat):
        rows = chat.c.get("/api/memory").json()["people"]
        return {r["name"]: (r["diet"], r["allergens"]) for r in rows}


class Cards(Base):
    def test_open_requests_show_restaurants_side_by_side(self):
        for text in ["dosa", "something spicy under 300", "10 mins delivery", "show me restaurants", "kuch meetha chahiye"]:  # fmt: skip
            with self.subTest(text):
                chat = self.chat().say(text)
                cards = chat.event["cards"]
                self.assertGreater(len(cards), 1)
                self.assertEqual(len({c["restaurant_id"] for c in cards}), len(cards))
                self.assertFalse(chat.cart)
                self.assertEqual(len(chat.offers), len(cards))

    def test_specific_requests_fill_the_cart_and_do_not_order(self):
        for text in ["order a masala dosa", "two idli", "add dosa"]:
            with self.subTest(text):
                chat = self.chat().say(text)
                self.assertTrue(chat.cart)
                self.assertFalse(chat.ticket)
                self.assertNotIn("preview_order", chat.trace)

    def test_a_suggestion_waits_for_a_yes(self):
        chat = self.chat().say("surprise me")
        self.assertFalse(chat.cart)
        self.assertEqual(len(chat.offers), 1)
        chat.say("add it")
        self.assertEqual(list(chat.cart), [chat.offers[0]["dish_id"]] if chat.offers else list(chat.cart))
        self.assertEqual(len(chat.cart), 1)
        self.assertIsNone(chat.order)

    def test_card_then_menu_then_dish(self):
        chat = self.chat().say("show me restaurants")
        second = chat.event["cards"][1]["restaurant_id"]
        chat.say("the second one")
        self.assertEqual(chat.event["menu"], second)
        chat.say("the first one")
        self.assertEqual(
            {dishes[k]["restaurant_id"] for k in chat.cart}, {second}, chat.message
        )

    def test_nothing_in_time_shows_the_quickest(self):
        chat = self.chat().say("10 mins delivery")
        etas = [c["arrives_in"] for c in chat.event["cards"]]
        self.assertEqual(etas, sorted(etas))
        self.assertGreater(etas[0], 10)
        self.assertIn("Set my location", chat.event["suggest"])

    def test_tap_obeys_chat_limits_and_profile(self):
        chat = self.chat(allergens=["dairy"]).say("something spicy under 300")
        pick = lambda key: chat.c.post("/api/pick", json={"dish_id": key})  # noqa: E731
        here = [d for d in dishes.values() if restaurants[d["restaurant_id"]]["city"] == "Bengaluru" and restaurants[d["restaurant_id"]]["is_open"]]  # fmt: skip
        dear = next(d for d in here if d["price"] > 300 and allowed(d, "veg", ["dairy"]))  # fmt: skip
        milky = next(d for d in here if "dairy" in d["allergens"])
        for bad in (dear["id"], milky["id"], "D0301", "D0026", "nope"):
            r = pick(bad)
            self.assertEqual(r.status_code, 400, r.text)
        self.assertFalse(chat.cart)
        self.assertEqual(pick(chat.offers[0]["dish_id"]).status_code, 200)
        self.assertEqual(len(chat.cart), 1)
        # A second restaurant opens a second cart, which keeps the limit.
        other = next(d for d in here if d["price"] > 300 and allowed(d, "veg", ["dairy"]) and d["id"] not in chat.cart)  # fmt: skip
        self.assertEqual(pick(other["id"]).status_code, 400)


class Carts(Base):
    def two(self):
        chat = self.chat().say("order masala dosa").say("order gulab jamun")
        self.assertEqual(set(self.carts(chat)), {1, 2}, chat.message)
        return chat

    def test_another_restaurant_opens_another_cart(self):
        self.two()

    def test_edits_reach_only_the_named_cart(self):
        chat = self.two().say("make it two in cart 1")
        rows = {r["number"]: r["quantity"] for r in chat.c.get("/api/carts").json()["carts"]}  # fmt: skip
        self.assertEqual(rows, {1: 2, 2: 1})
        chat.say("clear cart 2")
        self.assertEqual(set(self.carts(chat)), {1})

    def test_placing_orders_only_the_named_cart(self):
        for text in ["place the order of cart 1", "checkout cart one", "order cart 1", "pay for the first cart"]:  # fmt: skip
            with self.subTest(text):
                chat = self.two().say(text)
                self.assertTrue(chat.ticket, chat.message)
                self.assertIsNone(chat.order)  # Naming a cart is never the yes itself.
                chat.say("yes")
                order = tool(chat.c, "track_order")["order"]
                self.assertIn("Dosa", order["items"][0]["name"])
                self.assertEqual(order["cart"], 1)
                self.assertEqual(set(self.carts(chat)), {2})

    def test_yes_never_moves_to_another_cart(self):
        chat = self.two().say("checkout cart 1")
        old = chat.ticket
        chat.say("checkout cart 2")
        self.assertFalse(tool(chat.c, "place_order", confirmation_id=old)["ok"])
        chat.say("yes cart 1")
        self.assertIsNone(chat.order)

    def test_words_that_must_not_act_on_a_cart(self):
        for text in ["don't clear cart 1", "don't place the order of cart 1", "should I order cart 1?", "how do I clear cart 1?", "what's in cart 1?", "is cart 2 cheaper?", "never checkout cart 2", "checkout cart 4", "clear cart 4", "order both carts", "show my carts"]:  # fmt: skip
            with self.subTest(text):
                chat = self.two()
                before = self.carts(chat)
                chat.say(text)
                self.assertEqual(self.carts(chat), before, chat.message)
                chat.say("ok")
                self.assertIsNone(chat.order)

    def test_cancel_asks_which_order(self):
        chat = self.two()
        for n in (1, 2):
            chat.say(f"checkout cart {n}").say("yes")
        chat.say("cancel my order")
        states = lambda: {o["cart"]: o["status"] for o in chat.c.get("/api/orders").json()["orders"]}  # noqa: E731  # fmt: skip
        self.assertNotIn("CANCELLED", states().values())
        chat.say("cancel the order from cart 1")
        self.assertNotIn("CANCELLED", states().values())
        chat.say("yes")
        self.assertEqual(states()[1], "CANCELLED")
        self.assertNotEqual(states()[2], "CANCELLED")

    def test_five_carts_at_most(self):
        with closing(client()) as c:
            city = [r for r in restaurants.values() if r["city"] == "Bengaluru" and r["is_open"]]  # fmt: skip
            for n, r in enumerate(city[:6], 1):
                d = next(d for d in dishes.values() if d["restaurant_id"] == r["id"] and d["veg_type"] == "veg")  # fmt: skip
                ok = c.post("/api/pick", json={"dish_id": d["id"]}).status_code == 200
                self.assertEqual(ok, n <= 5)

    def test_stated_limit_stays_with_its_cart_after_reload(self):
        chat = self.chat().say("order masala dosa under 300")
        chat.offers, chat.context, chat.first = [], [], ""
        chat.say("make it two")
        self.assertEqual(list(chat.cart.values()), [1], chat.message)
        self.assertFalse(tool(chat.c, "add_to_cart", dish_id=next(iter(chat.cart)))["ok"])  # fmt: skip
        chat.say("no limit").say("make it two")
        self.assertEqual(list(chat.cart.values()), [2], chat.message)


class Mcp(Base):
    """The brief's eight tools, called the way an outside client calls them."""

    def call(self, c, name, **args):
        r = rpc(c, "tools/call", {"name": name, "arguments": args}).json()["result"]
        return r["structuredContent"]

    def test_contract_is_unchanged(self):
        with closing(client()) as c:
            tools = rpc(c, "tools/list", {}).json()["result"]["tools"]
            self.assertEqual(
                {t["name"]: t["inputSchema"].get("required", []) for t in tools},
                {
                    "search_restaurants": [], "get_menu": ["restaurant_id"],
                    "add_to_cart": ["dish_id"], "view_cart": [], "preview_order": [],
                    "place_order": ["confirmation_id"], "track_order": [],
                    "cancel_order": ["order_id"],
                },
            )  # fmt: skip

    def test_one_cart_flow_needs_no_cart_number(self):
        with closing(client()) as c:
            self.assertTrue(self.call(c, "add_to_cart", dish_id="D0001")["ok"])
            other = next(d["id"] for d in dishes.values() if d["restaurant_id"] == "R085" and d["veg_type"] == "veg")  # fmt: skip
            self.assertFalse(self.call(c, "add_to_cart", dish_id=other)["ok"])
            self.assertTrue(self.call(c, "add_to_cart", dish_id=other, cart=2)["ok"])
            ticket = self.call(c, "preview_order", cart=1)["confirmation_id"]
            placed = self.call(c, "place_order", confirmation_id=ticket, payment_method="upi")  # fmt: skip
            self.assertEqual(placed["order"]["items"][0]["id"], "D0001")
            self.assertEqual(placed["order"]["payment_status"], "SIMULATED")
            self.assertEqual(self.call(c, "view_cart")["cart"], 2)

    def test_no_tool_can_change_people_or_place(self):
        with closing(client()) as c:
            tools = rpc(c, "tools/list", {}).json()["result"]["tools"]
            for t in tools:
                self.assertFalse({"people", "person", "city", "address", "allergens"} & t["inputSchema"]["properties"].keys())  # fmt: skip


class People(Base):
    def test_unknown_person_is_asked_about_once(self):
        chat = self.chat(allergens=["dairy"]).say("order paneer for my mom")
        self.assertFalse(chat.cart)
        self.assertEqual(chat.pending["names"], ["Mom"])
        chat.say("vegetarian, no allergies")
        self.assertEqual(self.people(chat), {"Mom": ("veg", [])})
        self.assertIn("Paneer", str(self.carts(chat)[1]))
        chat.say("order paneer for mom")
        self.assertIsNone(chat.pending)
        # Mom's paneer never loosens the user's own allergy.
        self.assertEqual(chat.c.get("/api/profile").json()["allergens"], ["dairy"])
        chat.say("order paneer for me")
        self.assertEqual([k for k, (who, _) in self.carts(chat).items() if not who], [])

    def test_someone_elses_allergy_is_not_mine(self):
        for text, name, want in [
            ("my mom is allergic to peanuts", "Mom", ("", ["peanut"])),
            ("My friend Priya is vegetarian and allergic to soy", "Priya", ("veg", ["soy"])),
            ("my son can't have nuts", "Son", ("", ["nut"])),
            ("my dad doesn't eat meat", "Dad", ("veg", [])),
        ]:  # fmt: skip
            with self.subTest(text):
                chat = self.chat().say(text)
                self.assertEqual(self.people(chat)[name], want)
                self.assertEqual(chat.c.get("/api/profile").json()["allergens"], [])
                self.assertFalse(chat.cart)

    def test_allergy_inside_a_request_is_never_lost(self):
        for text in [
            "something sweet for my son who can't have nuts",
            "order dessert for my son, he is allergic to nuts",
            "order dessert for my son. He has a nut allergy",
            "my son is allergic to nuts, order dessert for him",
        ]:
            with self.subTest(text):
                chat = self.chat().say(text)
                if chat.pending:
                    chat.say("veg")
                if chat.offers:
                    chat.say("the first one")
                for k in chat.cart:
                    self.assertTrue(allowed(dishes[k], "veg", ["nut"]), dishes[k])
                self.assertIn("nut", str(self.people(chat)))

    def test_my_new_allergy_leaves_someone_elses_cart_alone(self):
        chat = self.chat().say("order gulab jamun for my mom")
        chat.say("vegetarian, no allergies")
        before = self.carts(chat)
        self.assertTrue(before[1][1])
        chat.say("I am allergic to milk")
        self.assertEqual(chat.c.get("/api/profile").json()["allergens"], ["dairy"])
        self.assertEqual(self.carts(chat), before)
        limits = chat.c.get("/api/carts").json()["carts"][0]["limits"]
        self.assertFalse(limits.get("exclude"), limits)

    def test_known_allergy_is_reminded_and_kept(self):
        chat = self.chat(allergens=["dairy"]).say("paneer")
        self.assertIn("dairy", chat.event["notice"])
        self.assertIn("This is for someone else", chat.event["suggest"])
        chat.say("This is for someone else")
        self.assertTrue(chat.pending)
        chat.say("veg, no allergies")
        self.assertTrue(chat.event["cards"])
        chat.say("the first one")
        self.assertEqual(self.carts(chat)[1][0], ["Guest"])
        chat.say("paneer for someone else")  # A guest is asked about every time.
        self.assertTrue(chat.pending)

    def test_new_fact_cleans_that_persons_cart_only(self):
        chat = self.chat().say("order paneer")
        chat.say("order paneer for mom").say("veg, no allergies")
        self.assertEqual(len(self.carts(chat)), 2, chat.message)
        chat.say("checkout")
        old = chat.ticket
        chat.say("my mom is allergic to milk")
        self.assertEqual([who for who, _ in self.carts(chat).values()], [[]])
        self.assertFalse(tool(chat.c, "place_order", confirmation_id=old)["ok"])

    def test_shared_food_suits_everyone(self):
        me = Profile(city="Pune", diet="nonveg", allergens=["egg"])
        known = {"Mom": {"diet": "jain", "allergens": ["soy"]}}
        both = together(me, known, ["me", "Mom"])
        self.assertEqual((both.diet, both.allergens), ("jain", ["egg", "soy"]))
        self.assertEqual(together(me, known, []), me)
        # A name that was forgotten falls back to the user's own rules.
        self.assertEqual(together(me, {}, ["Mom"]).allergens, ["egg"])

    def test_forgetting_a_person_applies_my_rules_again(self):
        chat = self.chat(allergens=["dairy"])
        chat.say("order paneer for mom").say("veg, no allergies")
        self.assertTrue(chat.cart)
        chat.c.delete("/api/people/Mom").raise_for_status()
        self.assertFalse(self.carts(chat))

    def test_time_words_are_not_people(self):
        for text in ["dosa for dinner", "biryani for two", "something for tonight", "10 idli for the office", "dosa for less"]:  # fmt: skip
            self.assertIsNone(nlu.eaters(text, [])[0], text)

    def test_tastes_come_from_orders(self):
        chat = self.chat().say("order masala dosa").say("checkout").say("yes")
        placed = tool(chat.c, "track_order")["order"]["items"][0]
        taste = chat.c.get("/api/memory").json()["taste"]
        self.assertEqual(taste["orders"], 1)
        self.assertEqual(taste["cuisines"], [placed["cuisine"]])
        chat.say("dosa")
        tags = {c["restaurant_id"]: c["tag"] for c in chat.event["cards"]}
        self.assertEqual(tags[placed["restaurant_id"]], "Ordered before")


class Places(Base):
    def spot(self, chat):
        p = chat.c.get("/api/profile").json()
        return p["city"], p["address"]

    def test_chat_changes_the_location(self):
        for text, want in {
            "deliver to Koramangala": ("Bengaluru", "Koramangala"),
            "I'm in Pune now": ("Pune", "City centre"),
            "change my location to Bandra, Mumbai": ("Mumbai", "Bandra, Mumbai"),
            "my address is 22 5th Main, HSR Layout": ("Bengaluru", "22 5th Main, HSR Layout"),
            "please deliver it to Indiranagar": ("Bengaluru", "Indiranagar"),
        }.items():  # fmt: skip
            with self.subTest(text):
                self.assertEqual(self.spot(self.chat().say(text)), want)

    def test_words_that_must_not_move_me(self):
        for text in ["don't change my location to Pune", "do you deliver to Pune?", "don't deliver to Koramangala", "should I change my location to Pune?", "deliver to Mars", "show restaurants in Delhi", "I am in the mood for dosa", "what if I'm in Pune?", "where are you delivering?"]:  # fmt: skip
            with self.subTest(text):
                chat = self.chat().say(text)
                self.assertEqual(self.spot(chat), ("Bengaluru", "City centre"), chat.message)  # fmt: skip

    def test_times_follow_the_location(self):
        chat = self.chat()
        far = lambda: tool(chat.c, "get_menu", restaurant_id="R001")["restaurants"][0]["travel_minutes"]  # noqa: E731  # fmt: skip
        before = far()
        chat.say("deliver to Electronic City")
        self.assertGreater(far(), before)

    def test_carts_from_another_city_wait(self):
        chat = self.chat().say("order dosa").say("checkout")
        old = chat.ticket
        chat.say("I'm in Pune now")
        self.assertFalse(chat.cart)
        self.assertFalse(tool(chat.c, "place_order", confirmation_id=old)["ok"])
        chat.say("checkout cart 1")
        self.assertFalse(chat.ticket)
        chat.say("change my location to Bengaluru")
        self.assertEqual(len(chat.cart), 1)

    def test_device_position(self):
        chat = self.chat()
        send = lambda **b: chat.c.post("/api/location", json=b)  # noqa: E731
        self.assertEqual(send(lat=12.9352, lng=77.6245).json()["profile"]["city"], "Bengaluru")  # fmt: skip
        self.assertIn("Koramangala", self.spot(chat)[1])
        self.assertEqual(send(lat=51.5, lng=-0.12).status_code, 400)
        self.assertIn("Koramangala", self.spot(chat)[1])

    def test_saved_places(self):
        chat = self.chat()
        chat.c.post("/api/location", json={"label": "Office", "city": "Pune", "area": "Baner"}).raise_for_status()  # fmt: skip
        chat.say("deliver to Koramangala, Bengaluru").say("deliver to my office")
        self.assertEqual(self.spot(chat), ("Pune", "Baner"))

    def test_every_area_is_near_its_city(self):
        for city, areas in places.AREAS.items():
            for name, (lat, lng) in areas.items():
                self.assertEqual(places.nearest(lat, lng), (city, name))


class Payment(Base):
    def test_method_is_recorded_and_naming_it_is_not_a_yes(self):
        chat = self.chat().say("order dosa").say("checkout").say("pay by upi")
        self.assertIsNone(chat.order)
        self.assertEqual(chat.event["payment"], "upi")
        for text in ["don't pay by card", "how do I pay?", "is upi okay?"]:
            chat.say(text)
            self.assertIsNone(chat.order, text)

    def test_unknown_method_is_refused(self):
        with closing(client()) as c:
            tool(c, "add_to_cart", dish_id="D0001")
            t = tool(c, "preview_order")["confirmation_id"]
            self.assertFalse(tool(c, "place_order", confirmation_id=t, payment_method="crypto")["ok"])  # fmt: skip
            self.assertTrue(tool(c, "place_order", confirmation_id=t)["ok"])


class Isolation(Base):
    def test_everything_belongs_to_one_user(self):
        a, b = self.chat(), self.chat()
        a.say("my mom is allergic to peanuts").say("order dosa")
        a.c.post("/api/location", json={"label": "Home", "area": "Hebbal"}).raise_for_status()  # fmt: skip
        self.assertFalse(self.people(b))
        self.assertFalse(self.carts(b))
        self.assertFalse(b.c.get("/api/places").json()["saved"])
        self.assertFalse(b.c.get("/api/orders").json()["orders"])
        self.assertEqual(b.c.post("/api/carts/2/use").status_code, 400)

    def test_all_new_routes_need_a_login(self):
        with closing(client()) as c:
            del c.headers["Authorization"]
            for method, path in [("GET", "carts"), ("POST", "carts"), ("POST", "carts/1/use"), ("DELETE", "limits"), ("POST", "pick"), ("GET", "memory"), ("PUT", "people"), ("DELETE", "people/Mom"), ("GET", "places"), ("POST", "location"), ("DELETE", "places/x"), ("GET", "home"), ("GET", "orders")]:  # fmt: skip
                r = c.request(method, "/api/" + path, json={})
                self.assertEqual(r.status_code, 401, path)

    def test_an_older_database_is_upgraded(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "old.db")
            with closing(sqlite3.connect(path)) as db:
                db.execute("CREATE TABLE users(id INTEGER PRIMARY KEY,email TEXT UNIQUE,password TEXT,profile TEXT NOT NULL,cart TEXT DEFAULT '{}',ticket TEXT,expires REAL,extra INTEGER DEFAULT 0)")  # fmt: skip
                db.execute("""INSERT INTO users(profile,cart,ticket) VALUES('{"city":"Pune","diet":"veg"}','{"D0001":2}','old')""")  # fmt: skip
                db.commit()
            code = "import store; store.init(); store.init()\nwith store.transaction() as db:\n u,p,c=store.user(db,1); print(c.lines, u['ticket'])"
            out = subprocess.run([sys.executable, "-c", code], env={**os.environ, "TWIGGY_DB": path}, capture_output=True, text=True, check=True)  # fmt: skip
            self.assertEqual(out.stdout.strip(), "{'D0001': 2} None")


if __name__ == "__main__":
    unittest.main()
