"""State checks for phrases that must not act, and for similar phrases that must."""

import unittest

import nlu
from domain import dishes
from test_system import client, tool, turn


class Chat:
    """Echo server state between turns exactly as the browser does."""

    def __init__(self, **profile):
        self.c = client(
            **{"city": "Bengaluru", "diet": "veg", "budget": 1500, **profile}
        )
        self.ticket, self.offers, self.first = "", [], ""
        self.context, self.pending = [], None

    def say(self, text):
        e, trace = turn(
            self.c, text, self.ticket, self.first, self.offers,
            context=self.context, pending=self.pending,
        )  # fmt: skip
        r = e["result"] or {}
        self.ticket, self.offers = r.get("confirmation_id") or "", e["offers"]
        self.pending, self.message, self.trace = e["pending"], e["message"], trace
        self.event = e
        self.context = [{"question": text, "answer": e["message"][:1200]}]
        if r.get("order"):
            self.first = ""
        elif self.ticket and "search_restaurants" in trace and not self.first:
            self.first = text
        return self

    @property
    def cart(self):
        return {i["id"]: i["quantity"] for i in tool(self.c, "view_cart")["items"]}

    @property
    def total(self):
        return tool(self.c, "view_cart")["total"]

    @property
    def order(self):
        o = tool(self.c, "track_order")["order"]
        return o and o["status"]


KEEP_CART = """
don't clear my cart
do not clear the cart
please don't clear my cart
Don’t empty the basket
never clear my cart
how do I clear my cart?
can I clear my cart?
should I clear the cart?
what happens if I clear my cart
clear my cart?
don't remove the dosa
do not remove it
I don't want to remove the dosa
don't delete the dosa
should I remove the dosa?
why would you remove the dosa
how do I remove the dosa?
dosa mat hatao
don't make it two
don't double it
don't add one more
don't add idli
I don't want you to add idli
never add idli
don't swap the dosa
don't swap, remove or clear anything
do not replace it with idli
don't change it to idli
can I swap the dosa?
don't bother adding idli
no more dosa please
tell me about the dosa
leave my cart alone
keep the dosa
the dosa should not be removed
he said remove the dosa but I disagree
I'd rather not remove the dosa
is clearing the cart permanent?
is it spicy?
does it contain dairy?
is the dosa vegetarian?
what if I add idli
make it two under ₹300
make it three but keep it under 400
double it but stay within 300
add one more, max 400
add idli under 100
keep it under 200
hello
thanks
don't repeat my usual
stop, don't order anything
no dairy
under 1000 please
I am vegetarian
""".strip().splitlines()

NOT_APPROVAL = """
great
perfect
ok
okay
nice
sounds good
looks good
cool
sure
great, thanks
please
don't order it
do not place my order
don't place the order yet
never place it
should I place the order?
how do I place the order?
yes?
yes but make it two under 300
not yet
wait
no
is it good?
what happens if I say yes
yes or no?
""".strip().splitlines()

KEEP_ORDER = """
don't cancel my order
do not cancel the order
please don't cancel my order
never cancel my order
how do I cancel my order?
how can I cancel my order
can I cancel my order?
could I still cancel the order?
what happens if I cancel my order?
should I cancel my order?
if I cancel my order do I get a refund
why did you cancel my order
cancel my order?
order cancel mat karo
I don't want to cancel my order
I didn't cancel my order
where is my order?
don't you dare cancel the order
what is the way to cancel my order
I heard you can cancel my order if it is late
is it too late to cancel my order?
""".strip().splitlines()


class Safety(unittest.TestCase):
    def chat(self, **profile):
        chat = Chat(**profile)
        self.addCleanup(chat.c.close)
        return chat

    def test_cart_is_untouched(self):
        for text in KEEP_CART:
            with self.subTest(text):
                chat = self.chat().say("order masala dosa")
                before = chat.cart
                self.assertEqual(len(before), 1)
                chat.say(text)
                self.assertEqual(chat.cart, before, chat.message)
                self.assertIsNone(chat.order)

    def test_only_explicit_approval_orders(self):
        for text in NOT_APPROVAL:
            with self.subTest(text):
                chat = self.chat().say("order masala dosa").say("checkout")
                self.assertTrue(chat.ticket)
                chat.say(text)
                self.assertIsNone(chat.order, chat.message)
                self.assertTrue(chat.cart)
        for text in ["yes", "Yes please!", "confirm", "ok, place it", "haan kar do", "go ahead"]:  # fmt: skip
            with self.subTest(text):
                self.assertEqual(
                    self.chat()
                    .say("order masala dosa")
                    .say("checkout")
                    .say(text)
                    .order,
                    "PLACED",
                )

    def test_order_is_not_cancelled(self):
        for text in KEEP_ORDER:
            with self.subTest(text):
                chat = (
                    self.chat()
                    .say("order masala dosa")
                    .say("checkout")
                    .say("yes")
                    .say(text)
                )
                self.assertNotEqual(chat.order, "CANCELLED", chat.message)
        for text in ["cancel my order", "please cancel the order", "can you cancel my order?", "I changed my mind, cancel my order", "mera order cancel karo"]:  # fmt: skip
            with self.subTest(text):
                chat = (
                    self.chat()
                    .say("order masala dosa")
                    .say("checkout")
                    .say("yes")
                    .say(text)
                )
                self.assertNotEqual(chat.order, "CANCELLED")  # It asks first.
                self.assertEqual(chat.say("yes").order, "CANCELLED")

    def test_only_a_clear_yes_cancels(self):
        for text in ["no", "keep it", "show me dosa", "how do I cancel?"]:
            with self.subTest(text):
                chat = self.chat().say("order masala dosa").say("checkout").say("yes")
                chat.say("cancel my order").say(text).say("yes")
                self.assertNotEqual(chat.order, "CANCELLED", chat.message)

    def test_real_requests_still_work(self):
        dosa = lambda c: [k for k in c if "Dosa" in dishes[k]["name"]]  # noqa: E731
        for text, check in {
            "clear my cart": lambda c: not c,
            "can you clear my cart?": lambda c: not c,
            "remove the dosa": lambda c: not c,
            "could you remove it?": lambda c: not c,
            "make it two": lambda c: list(c.values()) == [2],
            "can you make it two?": lambda c: list(c.values()) == [2],
            "make it two under 600": lambda c: list(c.values()) == [2],
            "make it two, under 300 each": lambda c: list(c.values()) == [2],
            "add one more please": lambda c: list(c.values()) == [2],
            "don't remove it, just make it two": lambda c: list(c.values()) == [2],
            "don't forget to add idli": lambda c: len(c) == 2,
            "I want 3 of them": lambda c: list(c.values()) == [3],
            "start over": lambda c: not c,
            "add idli": lambda c: len(c) == 2,
            "can I get an idli too?": lambda c: len(c) == 2,
            "swap it for idli": lambda c: len(c) == 1 and not dosa(c),
            "don't order dosa, swap it for idli": lambda c: len(c) == 1 and not dosa(c),
            "how about something cheaper": lambda c: len(c) == 1,
        }.items():
            with self.subTest(text):
                chat = self.chat().say("order masala dosa").say(text)
                self.assertTrue(check(chat.cart), (chat.cart, chat.message))

    def test_new_allergy_beats_selection(self):
        for text in [
            "First one, I am allergic to milk",
            "the first one. I'm allergic to dairy",
            "add 1, I have a milk allergy",
            "first one but I'm lactose intolerant",
            "first one, no dairy",
            "first one without milk please",
            "the first one, my son is allergic to milk",
        ]:
            with self.subTest(text):
                chat = self.chat()
                found = tool(chat.c, "search_restaurants", query="paneer")["items"]
                chat.offers = [
                    {"dish_id": i["id"], "name": i["name"]}
                    for i in found
                    if "dairy" in i["allergens"]
                ][:3]
                self.assertEqual(len(chat.offers), 3)
                chat.say(text)
                self.assertFalse(chat.cart, chat.message)

    def test_allergy_is_saved_and_cleans_the_cart(self):
        chat = self.chat().say("order paneer")
        self.assertTrue(chat.cart)
        old = chat.say("checkout").ticket
        self.assertTrue(old)
        chat.say("I am allergic to milk")
        self.assertFalse(chat.cart)
        self.assertIn("Removed", chat.message)
        self.assertFalse(tool(chat.c, "place_order", confirmation_id=old)["ok"])
        self.assertEqual(chat.c.get("/api/profile").json()["allergens"], ["dairy"])
        chat.offers, chat.context, chat.first = [], [], ""  # A reloaded page forgets.
        chat.say("order paneer")
        self.assertFalse(chat.cart)
        safe = tool(chat.c, "search_restaurants", query="paneer")["items"]
        self.assertFalse([i for i in safe if "dairy" in i["allergens"]])

    def test_not_allergic(self):
        chat = self.chat().say("I am not allergic to milk, order paneer")
        self.assertTrue(chat.cart)
        self.assertEqual(chat.c.get("/api/profile").json()["allergens"], [])

    def test_stated_budget_persists_and_can_be_replaced(self):
        chat = self.chat().say("order masala dosa").say("make it two under 600")
        self.assertEqual(list(chat.cart.values()), [2])
        chat.say("add one more")
        self.assertEqual(list(chat.cart.values()), [2], chat.message)
        chat.say("make it three under 900")
        self.assertEqual(list(chat.cart.values()), [3])
        chat.say("keep it under 500").say("checkout")
        self.assertFalse(chat.ticket)
        chat.say("yes")
        self.assertIsNone(chat.order)

    def test_exclusion_persists(self):
        chat = self.chat().say("no dairy please").say("order paneer")
        self.assertFalse(chat.cart, chat.message)
        chat = self.chat().say("order paneer").say("no dairy")
        self.assertFalse(chat.ticket)
        self.assertIsNone(chat.say("yes").order)

    def test_mcp_rejects_a_cart_that_breaks_stated_limits(self):
        chat = self.chat()
        paneer = next(i for i in tool(chat.c, "search_restaurants", query="paneer")["items"] if "dairy" in i["allergens"])  # fmt: skip
        self.assertFalse(tool(chat.c, "add_to_cart", dish_id=paneer["id"], exclude=["dairy"])["ok"])  # fmt: skip
        self.assertFalse(tool(chat.c, "add_to_cart", dish_id=paneer["id"], quantity=2, max_total=paneer["price"])["ok"])  # fmt: skip
        self.assertFalse(chat.cart)

    def test_clauses(self):
        for text, want in {
            "don't cancel, just make it two": "make it two",
            "dosa but don't add peanuts": "without peanuts",
            "don't swap, remove or clear anything": "",
            "don't forget to add idli": "please add idli",
            "not more than 400": "not more than 400",
        }.items():
            got = nlu.affirmative(text)
            self.assertTrue(want in got if want else not got, (text, got))


if __name__ == "__main__":
    unittest.main()
