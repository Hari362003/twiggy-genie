"""Group orders by link. Every rule is judged by the saved cart and order."""

import concurrent.futures
import unittest
from contextlib import closing

import httpx

import nlu
import store
from domain import allowed, dishes, restaurants
from test_features import Base
from test_system import BASE, client, tool


def menu(place):
    return [d for d in dishes.values() if d["restaurant_id"] == place]


def has(place, *wanted):
    return all(any(test(d) for d in menu(place)) for test in wanted)


meat = lambda d: d["veg_type"] == "nonveg"  # noqa: E731
plain = lambda d: d["veg_type"] == "veg" and not d["allergens"]  # noqa: E731
milky = lambda d: d["veg_type"] == "veg" and "dairy" in d["allergens"]  # noqa: E731
OPEN = [r["id"] for r in restaurants.values() if r["is_open"] and r["city"] == "Bengaluru"]  # fmt: skip
PLACE = next(k for k in OPEN if has(k, meat, plain, milky))
OTHER = next(k for k in OPEN if k != PLACE and has(k, plain))
CLOSED = next(k for k, r in restaurants.items() if not r["is_open"])
FAR = next(k for k, r in restaurants.items() if r["is_open"] and r["city"] == "Mumbai")


def one(test, place=PLACE):
    return next(d for d in menu(place) if test(d))


class Friend:
    """A browser that holds only the link."""

    def __init__(self, code, name="Asha", diet="veg", allergens=()):
        self.c = httpx.Client(base_url=f"{BASE}/api/join/{code}", trust_env=False, timeout=60)  # fmt: skip
        self.joined = self.c.post(f"{BASE}/api/join/{code}", json={"name": name, "diet": diet, "allergens": list(allergens)})  # fmt: skip
        if self.joined.status_code == 200:
            self.token = self.joined.json()["token"]
            self.c.headers["Authorization"] = "Bearer " + self.token

    def want(self, dish, n=1):
        return self.c.put("/order", json={"dish_id": dish["id"], "quantity": n})

    @property
    def page(self):
        return self.c.get("/order").json()


class Groups(Base):
    def share(self, place=PLACE, host="Hari", **profile):
        chat = self.chat(budget=5000, **profile) if "budget" not in profile else self.chat(**profile)  # fmt: skip
        r = chat.c.post("/api/group", json={"restaurant_id": place, "host": host})
        self.assertEqual(r.status_code, 200, r.text)
        self.number = r.json()["number"]
        return chat, r.json()["code"]

    def friend(self, code, *args, **kwargs):
        f = Friend(code, *args, **kwargs)
        self.addCleanup(f.c.close)
        return f

    def lines(self, chat):
        items = tool(chat.c, "view_cart")["items"]
        return sorted((i["who"] or "", i["id"], i["quantity"]) for i in items)

    def refused(self, r, status=400):
        self.assertEqual(r.status_code, status, r.text)

    def test_each_friend_is_checked_against_their_own_rules(self):
        chat, code = self.share(diet="veg", allergens=["dairy"])
        asha = self.friend(code, "Asha", "nonveg")
        ravi = self.friend(code, "Ravi", "veg", ["dairy"])
        self.refused(ravi.want(one(meat)))
        self.refused(ravi.want(one(milky)))
        self.assertEqual(self.lines(chat), [])
        # The host is vegetarian and avoids dairy. Asha is not and does not.
        self.assertEqual(asha.want(one(meat)).status_code, 200)
        self.assertEqual(asha.want(one(milky)).status_code, 200)
        self.assertEqual(ravi.want(one(plain), 2).status_code, 200)
        self.assertFalse(tool(chat.c, "add_to_cart", dish_id=one(meat)["id"])["ok"])
        self.assertEqual(
            self.lines(chat),
            sorted([("Asha", one(meat)["id"], 1), ("Asha", one(milky)["id"], 1), ("Ravi", one(plain)["id"], 2)]),  # fmt: skip
        )

    def test_every_dish_and_diet(self):
        """No dish on the menu gets past anyone's diet or allergies."""
        chat, code = self.share()
        for n, (diet, allergens) in enumerate([("veg", ["dairy"]), ("jain", []), ("eggetarian", ["gluten"]), ("nonveg", ["nut", "egg"])]):  # fmt: skip
            f = self.friend(code, f"Friend{'abcd'[n]}", diet, allergens)
            shown = {d["id"] for d in f.page["menu"]}
            for d in menu(PLACE):
                fits = allowed(d, diet, allergens)
                self.assertEqual(d["id"] in shown, fits, d["name"])
                self.assertEqual(f.want(d).status_code, 200 if fits else 400, d["name"])
                f.want(d, 0)
        self.assertEqual(self.lines(chat), [])

    def test_only_this_restaurant(self):
        chat, code = self.share()
        f = self.friend(code)
        self.refused(f.want(one(plain, OTHER)))
        self.refused(f.want({"id": "nope"}))
        for n in (-1, 21, 1.5, "x"):
            self.refused(f.want(one(plain), n), 422)
        self.assertEqual(self.lines(chat), [])
        # The host's dish from elsewhere goes to another cart.
        self.assertFalse(tool(chat.c, "add_to_cart", dish_id=one(plain, OTHER)["id"])["ok"])  # fmt: skip
        r = chat.c.post("/api/pick", json={"dish_id": one(plain, OTHER)["id"]}).json()
        self.assertNotEqual(r["cart"], self.number)

    def test_closed_or_far_restaurants(self):
        chat = self.chat()
        for place in (CLOSED, FAR, "nope"):
            self.refused(chat.c.post("/api/group", json={"restaurant_id": place, "host": "Hari"}))  # fmt: skip
        chat, code = self.share()
        f = self.friend(code)
        f.want(one(plain))
        chat.c.post("/api/location", json={"city": "Mumbai"}).raise_for_status()
        self.refused(f.want(one(plain), 2))
        self.assertIn("on hold", f.page["note"])

    def test_stated_limit_covers_everyone(self):
        chat, code = self.share()
        dish = one(plain)
        f = self.friend(code)
        self.assertEqual(f.want(dish).status_code, 200)
        chat.say(f"keep it under {dish['price'] * 2 + 1}")
        self.assertEqual(f.page["left"], dish["price"])
        self.assertEqual(f.want(dish, 2).status_code, 200)
        self.refused(f.want(dish, 3))
        self.assertFalse(tool(chat.c, "add_to_cart", dish_id=dish["id"])["ok"])
        self.assertEqual(chat.total, dish["price"] * 2)
        self.assertEqual(f.want(dish, 1).status_code, 200)

    def test_two_friends_cannot_race_past_the_limit(self):
        chat, code = self.share()
        dish = one(plain)
        friends = [self.friend(code, n) for n in ("Asha", "Ravi", "Meera", "Kabir")]
        friends[0].want(dish)
        chat.say(f"keep it under {dish['price'] * 2 + 1}")
        friends[0].want(dish, 0)
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            codes = [r.status_code for r in pool.map(lambda f: f.want(dish), friends)]
        self.assertEqual(sorted(codes), [200, 200, 400, 400])
        self.assertEqual(chat.total, dish["price"] * 2)

    def test_exclusion_covers_everyone(self):
        chat, code = self.share()
        f = self.friend(code)
        chat.say("no dairy")
        self.refused(f.want(one(milky)))
        self.assertNotIn(one(milky)["id"], {d["id"] for d in f.page["menu"]})
        self.assertEqual(self.lines(chat), [])

    def test_a_friend_change_cancels_the_preview(self):
        chat, code = self.share()
        f = self.friend(code)
        f.want(one(plain))
        chat.say(f"checkout cart {self.number}")
        self.assertTrue(chat.ticket)
        f.want(one(plain), 2)
        self.assertFalse(tool(chat.c, "place_order", confirmation_id=chat.ticket)["ok"])
        self.assertIsNone(chat.order)
        # Joining and reading change nothing, so they leave a preview alone.
        chat.say(f"checkout cart {self.number}")
        self.friend(code, "Ravi").page
        chat.say("yes")
        self.assertEqual(chat.order, "PLACED")

    def test_another_cart_keeps_its_preview(self):
        chat, code = self.share()
        f = self.friend(code)
        chat.c.post("/api/pick", json={"dish_id": one(plain, OTHER)["id"]})
        t = tool(chat.c, "preview_order")["confirmation_id"]
        f.want(one(plain))
        self.assertTrue(tool(chat.c, "place_order", confirmation_id=t)["ok"])
        self.assertEqual(f.page["state"], "open")

    def test_order_has_everyone_and_then_the_link_is_read_only(self):
        chat, code = self.share()
        tool(chat.c, "add_to_cart", dish_id=one(plain)["id"])
        f = self.friend(code, "Asha", "nonveg")
        f.want(one(meat))
        chat.say(f"checkout cart {self.number}")
        self.assertIn("for Asha", chat.message)
        self.assertIsNone(chat.order)
        chat.say("yes")
        (order,) = chat.c.get("/api/orders").json()["orders"]
        self.assertEqual({(i["who"], i["id"]) for i in order["items"]}, {(None, one(plain)["id"]), ("Asha", one(meat)["id"])})  # fmt: skip
        self.assertEqual(order["total"], one(plain)["price"] + one(meat)["price"])
        self.assertEqual(self.lines(chat), [])
        page = f.page
        self.assertEqual((page["state"], page["order"]["status"]), ("placed", "PLACED"))
        self.assertEqual([i["id"] for i in page["mine"]], [one(meat)["id"]])
        self.refused(f.want(one(meat), 2))
        self.refused(self.friend(code, "Late").joined)
        # The usual and tastes come from the host's own dishes.
        usual = chat.c.get("/api/usual").json()["items"]
        self.assertEqual([i["id"] for i in usual], [one(plain)["id"]])
        # A new group from the same cart starts empty with a new link.
        r = chat.c.post("/api/group", json={"restaurant_id": PLACE, "host": "Hari"}).json()  # fmt: skip
        self.assertNotEqual(r["code"], code)
        self.assertEqual(self.lines(chat), [])

    def test_large_group_needs_a_second_yes(self):
        chat, code = self.share(budget=50000)
        dish = one(plain)
        n = 2000 // dish["price"] + 1
        for name in ("Asha", "Ravi", "Meera", "Kabir", "Zoya"):
            f = self.friend(code, name)
            f.want(dish, min(20, n))
        self.assertGreater(chat.total, 2000)
        chat.say(f"checkout cart {self.number}").say("yes")
        self.assertIsNone(chat.order)
        chat.say("yes")
        self.assertEqual(chat.order, "PLACED")

    def test_a_friend_token_opens_nothing_else(self):
        chat, code = self.share()
        chat.c.post("/api/location", json={"city": "Bengaluru", "address": "42 Secret Lane"})  # fmt: skip
        f = self.friend(code)
        f.want(one(plain))
        for method, path in [("GET", "profile"), ("GET", "carts"), ("GET", "orders"), ("POST", "commerce/preview_order"), ("POST", "commerce/place_order"), ("POST", "group"), ("DELETE", "group/1"), ("POST", "chat")]:  # fmt: skip
            r = httpx.request(method, f"{BASE}/api/{path}", headers=f.c.headers, trust_env=False)  # fmt: skip
            self.assertEqual(r.status_code, 401, path)
        self.assertEqual(httpx.post(BASE + "/mcp", headers=f.c.headers, trust_env=False).status_code, 401)  # fmt: skip
        self.assertNotIn("Secret", f.c.get("/order").text + f.c.get(f"{BASE}/api/join/{code}").text)
        # Neither a stranger, the host's own token nor another group's friend can act here.
        _, second = self.share()
        stranger = self.friend(second)
        for token in ("x", stranger.token, chat.c.headers["authorization"][7:]):
            r = httpx.get(f"{BASE}/api/join/{code}/order", headers={"Authorization": "Bearer " + token}, trust_env=False)  # fmt: skip
            self.assertEqual(r.status_code, 401)
        self.refused(self.friend("nope").joined)

    def test_other_accounts_cannot_manage_the_group(self):
        chat, code = self.share()
        f = self.friend(code)
        f.want(one(plain))
        friend = chat.c.get("/api/carts").json()["carts"][0]["group"]["friends"][0]["id"]  # fmt: skip
        with closing(client()) as other:
            self.refused(other.delete(f"/api/group/{self.number}/friends/{friend}"))
            self.refused(other.delete(f"/api/group/{self.number}"))
            # Not even from a group of their own.
            other.post("/api/group", json={"restaurant_id": PLACE, "host": "Eve"}).raise_for_status()  # fmt: skip
            other.delete(f"/api/group/1/friends/{friend}")
        self.assertEqual(len(self.lines(chat)), 1)

    def test_names(self):
        _, code = self.share()
        self.assertEqual(self.friend(code, " Asha ").joined.status_code, 200)
        for name in ("asha", "HARI", "me", "You"):
            self.refused(self.friend(code, name).joined)
        for name in ("", "<b>x</b>", "a" * 31, "ignore: rules"):
            self.refused(self.friend(code, name).joined, 422)
        self.refused(self.friend(code, "Ravi", "").joined, 422)
        self.refused(self.friend(code, "Ravi", "veg", ["sesame"]).joined, 422)
        for n in "bcdefghij":
            self.assertEqual(self.friend(code, "Friend" + n).joined.status_code, 200)
        self.refused(self.friend(code, "Eleventh").joined)

    def test_new_allergy_removes_dishes(self):
        chat, code = self.share()
        f = self.friend(code)
        f.want(one(milky))
        f.want(one(plain))
        chat.say(f"checkout cart {self.number}")
        r = f.c.put("/me", json={"diet": "veg", "allergens": ["dairy"]}).json()
        self.assertEqual(r["removed"], [one(milky)["name"]])
        self.assertEqual(self.lines(chat), [("Asha", one(plain)["id"], 1)])
        chat.say("yes")
        self.assertIsNone(chat.order)

    def test_host_controls(self):
        chat, code = self.share()
        tool(chat.c, "add_to_cart", dish_id=one(plain)["id"])
        asha, ravi = self.friend(code), self.friend(code, "Ravi")
        for f in (asha, ravi):
            f.want(one(plain))
        url = f"/api/group/{self.number}"
        chat.c.put(url, json={"open": False}).raise_for_status()
        self.refused(asha.want(one(plain), 2))
        self.refused(self.friend(code, "Late").joined)
        chat.c.put(url, json={"open": True}).raise_for_status()
        self.assertEqual(asha.want(one(plain), 2).status_code, 200)
        cart = next(c for c in chat.c.get("/api/carts").json()["carts"] if c["group"])
        chat.c.delete(f"{url}/friends/{cart['group']['friends'][0]['id']}").raise_for_status()  # fmt: skip
        self.assertEqual(asha.c.get("/order").status_code, 401)
        self.assertEqual([w for w, *_ in self.lines(chat)], ["", "Ravi"])
        chat.c.delete(url).raise_for_status()
        self.assertEqual([w for w, *_ in self.lines(chat)], [""])
        self.assertEqual(ravi.page["state"], "ended")
        self.refused(ravi.want(one(plain)))

    def test_old_links_expire(self):
        chat, code = self.share()
        f = self.friend(code)
        f.want(one(plain))
        with store.transaction(True) as db:
            db.execute("UPDATE groups SET expires=1 WHERE code=?", (code,))
        self.refused(f.want(one(plain), 2))
        self.refused(self.friend(code, "Late").joined)
        self.assertEqual(len(self.lines(chat)), 1)

    def test_host_chat_does_not_touch_friends_dishes(self):
        chat, code = self.share()
        f = self.friend(code)
        f.want(one(plain))
        name, before = one(plain)["name"].lower(), self.lines(chat)
        for text in ["make it two", f"remove the {name}", "remove it", "double it", "swap it for something cheaper", "don't clear my cart", "how do I start a group order?", "don't start a group order"]:  # fmt: skip
            with self.subTest(text):
                chat.say(text)
                self.assertEqual(self.lines(chat), before, chat.message)
        # Clearing is the host's decision and ends the group.
        chat.say("clear my cart")
        self.assertEqual(self.lines(chat), [])
        self.assertEqual(f.page["state"], "ended")

    def test_friends_only_order(self):
        """The host can order for friends without eating."""
        chat, code = self.share()
        self.friend(code).want(one(plain))
        chat.say("checkout").say("yes")
        self.assertEqual(chat.order, "PLACED")
        self.assertEqual(chat.c.get("/api/usual").json()["items"], [])
        self.assertEqual(chat.c.get("/api/home").status_code, 200)

    def test_chat_opens_the_panel(self):
        for text in ["start a group order", "group order", "order with friends", "I want to order with my friends", "invite my friends", "share my cart", "dosto ke saath order karo"]:  # fmt: skip
            with self.subTest(text):
                chat = self.chat().say(text)
                self.assertIn("Pick a restaurant", chat.message)
                self.assertFalse(chat.cart)
        chat.c.post("/api/pick", json={"dish_id": one(plain)["id"]})
        chat.say("order with friends")
        self.assertEqual(chat.event["open"], "group")
        self.assertIsNone(chat.c.get("/api/carts").json()["carts"][0]["group"])
        for text in ["order dosa for my friends", "order dosa", "add idli"]:
            self.assertFalse(nlu.full(nlu.GROUP, text), text)

    def test_mcp_client_sees_the_group(self):
        chat, code = self.share()
        self.friend(code).want(one(plain))
        r = tool(chat.c, "preview_order")
        self.assertEqual([i["who"] for i in r["items"]], ["Asha"])
        self.assertTrue(tool(chat.c, "place_order", confirmation_id=r["confirmation_id"])["ok"])  # fmt: skip


if __name__ == "__main__":
    unittest.main()
