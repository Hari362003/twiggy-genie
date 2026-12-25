"""Deterministic conversation controller. Every action goes through the injected MCP caller."""

import re

from pydantic import BaseModel, Field

import cards as deck
import nlu
from cards import Offer
from domain import NO_CAP, Diet, Payment, broken, dishes
from nlu import Plan, extract


class Limits(BaseModel):
    """What the user stated for this basket. It is stored with the cart and can only restrict."""

    max_price: int = Field(100000, ge=0)
    max_eta: int = Field(10000, ge=0)
    exclude: list[str] = Field([], max_length=20)
    avoid: list[str] = Field([], max_length=20)
    diet: Diet | None = None


class Pending(BaseModel):
    """A request waiting for one answer: what does this person eat?"""

    names: list[str] = Field(min_length=1, max_length=5)
    text: str = Field("", max_length=800)


class Reply(BaseModel):
    text: str
    lead: str = ""  # What the browser shows when cards say the rest.
    result: object = None
    offers: list[Offer] = []
    cards: list[deck.Card] = []
    menu: str = ""  # A restaurant whose menu the browser should open.
    open: str = ""  # A panel the browser should open: location, memory or group.
    suggest: list[str] = []
    notice: str = ""  # A reminder of something remembered.
    pending: Pending | None = None
    payment: Payment | None = None


UNVERIFIABLE = "I cannot verify a {}-free dish from the menu data, so I won't guess. Please check with the restaurant."
FIX = " Remove it, make it smaller, ask for a swap, or tell me a new limit."
UNCHANGED = "Okay. I haven't changed or ordered anything."
WHICH = "Which dish should I change?"
UNCLEAR = "Which dish or cuisine would you like?"
STARTERS = ["Surprise me", "Show me what's open", "My usual"]
NOTHING = "Your cart is empty. Which dish would you like?"
EDITS = re.compile(r"(?:make (?:it|that)|remove|swap|replace)\b")
ORDINALS = {"first": 0, "1st": 0, "pehla": 0, "second": 1, "2nd": 1, "dusra": 1, "third": 2, "3rd": 2, "fourth": 3, "4th": 3, "fifth": 4, "5th": 4}  # fmt: skip


PAY = {"cod": "Cash on delivery", "upi": "UPI", "card": "Card"}


def names(people):
    """ "you and Mom" from ["me", "Mom"]."""
    words = ["you" if n == "me" else n for n in people] or ["you"]
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def heading(r):
    who = f" for {names(r.people)}" if r.people else ""
    return f"Cart {r.cart}{who} · {r.items[0].restaurant} · {max(i.eta for i in r.items)} min"


def lines(r):
    return "\n".join(
        f"{i.quantity} × {i.name}{f' for {i.who}' if i.who else ''} · ₹{i.price * i.quantity}"
        for i in r.items
    )


def preview(r, payment="cod"):
    text = f"{heading(r)}\n{lines(r)}\nTotal ₹{r.total}, delivered to {r.address}. {PAY[payment]}, simulated."
    if r.needs_extra_confirmation:
        text += f" This is {' and '.join(r.extra_confirmation_reasons)}, so I'll ask you twice."
    return text + " Reply yes to place this order."


def summary(r):
    text = f"{heading(r)}\n{lines(r)}\nTotal ₹{r.total}."
    if r.needs_extra_confirmation:
        text += f" That is {' and '.join(r.extra_confirmation_reasons)}."
    return text + " Say checkout when you're ready."


def second_check(r):
    return f"Not placed yet. ₹{r.total} is {' and '.join(r.extra_confirmation_reasons)}. Are you sure? Reply yes once more."


def describe(items):
    return "\n".join(
        f"{n}. {i.name} · {i.restaurant} · ₹{i.price} · {i.eta} min · {i.rating}★"
        for n, i in enumerate(items, 1)
    )


def about(items):
    """What the menu lists for these dishes. It never calls a dish safe."""
    return "\n".join(
        f"{i.name}: {i.veg_type}, spice {i.spice_level}/5, ₹{i.price}, {i.eta} min, "
        f"listed allergens: {', '.join(i.allergens) or 'none'}"
        for i in items
    )


def merge(plan, prior):
    """Limits stated for this basket keep applying to later turns."""
    if prior:
        plan.max_price = min(plan.max_price, prior.max_price)
        plan.max_eta = min(plan.max_eta, prior.max_eta)
        plan.exclude = sorted({*plan.exclude, *prior.exclude})
        plan.avoid = sorted({*plan.avoid, *prior.avoid} - set(plan.query.split()))
        plan.diet = plan.diet or prior.diet
    return plan


class Conversation:
    """One turn about food. account holds what the user told us; call reaches the MCP tools."""

    def __init__(self, turn, profile, call, account, fixed=False):
        self.turn, self.p, self.account = turn, profile, account
        self.fixed = fixed  # The user named a cart, so nothing may go into another one.
        self.now = extract(turn.text)
        self.raw = call
        self.left_out = {}
        stored = account.limits()
        self.prior = None
        if stored:
            self.prior = Plan(**Limits(**stored).model_dump())
        elif turn.previous:
            self.prior = extract(turn.previous)
        if self.prior:  # A newly stated number replaces the old one.
            if self.now.max_price < NO_CAP:
                self.prior.max_price = NO_CAP
            if self.now.max_eta < 10000:
                self.prior.max_eta = 10000
        self.limits = merge(self.now.model_copy(deep=True), self.prior)

    def keep_exclusions(self):
        """An ingredient to avoid is kept even when the rest of the message leads nowhere."""
        if self.limits.exclude or self.limits.avoid:
            stored = self.account.limits()
            self.account.keep_limits(
                {**stored, "exclude": self.limits.exclude, "avoid": self.limits.avoid}
            )

    async def call(self, name, **args):
        """The only route to the tools. Every cart write carries the stated limits."""
        if name == "add_to_cart" and args.get("action", "add") not in ("remove", "clear"):  # fmt: skip
            args["exclude"] = self.limits.exclude
            if self.limits.max_price < NO_CAP:
                args["max_total"] = self.limits.max_price
        return await self.raw(name, **args)

    async def put(self, dish_id, restaurant_id, quantity):
        """Add a dish to the cart it belongs in. Another restaurant means another cart."""
        number = 0 if self.fixed else self.account.cart_for(restaurant_id)
        extra = {"cart": number} if number else {}
        return await self.call(
            "add_to_cart", dish_id=dish_id, quantity=quantity, **extra
        )

    def keep_limits(self):
        kept = Limits(**self.limits.model_dump(include=set(Limits.model_fields)))
        self.account.keep_limits(kept.model_dump(exclude_defaults=True))

    def problem(self, r):
        """Why the current cart breaks a limit stated in the conversation, if it does."""
        return broken(self.limits.model_dump(), r.items, r.total)

    async def find(self, plan, cap, **extra):
        """Search, then apply name and meat filters that the tool does not offer."""
        args = plan.model_dump(
            include={"query", "cuisine", "restaurant_name", "diet", "exclude", "max_eta",
                     "min_spice", "max_spice", "min_rating", "sort"}
        )  # fmt: skip
        r = await self.call(
            "search_restaurants", **{**args, "max_price": cap, "limit": 100, **extra}
        )
        for k, n in r.left_out.items():
            self.left_out[k] = max(n, self.left_out.get(k, 0))
        if r.note and plan.query:  # Matched a restaurant name, not the dish.
            return []
        return [
            i
            for i in r.items
            if not any(w in i.name.lower() for w in plan.avoid)
            and not (plan.nonveg and i.veg_type != "nonveg")
        ]

    async def show(self):
        """Checkout: the only place that asks for a confirmation id."""
        self.keep_limits()
        issue = self.problem(await self.call("view_cart"))
        if issue:  # No confirmation id, so "yes" cannot order this cart.
            return Reply(text=issue + FIX)
        r = await self.call("preview_order")
        lead = "Check your order. Nothing is placed yet."
        if r.needs_extra_confirmation:
            lead += f" It is {' and '.join(r.extra_confirmation_reasons)}, so I'll ask you twice."
        return Reply(
            text=preview(r, self.turn.payment), lead=lead, result=r, payment=self.turn.payment
        )  # fmt: skip

    async def done(self, r, lead=""):
        """After a cart change: show the cart and stop. Nothing is ordered from here."""
        self.keep_limits()
        if not r.items:
            return Reply(
                text=lead or "Your cart is empty. What would you like?", result=r
            )
        if issue := self.problem(r):
            return Reply(text=issue + FIX, result=r)
        return Reply(
            text=(lead + "\n" if lead else "") + summary(r),
            result=r,
            suggest=[f"Checkout cart {r.cart}", "Make it two", "Something cheaper"]
            if len(r.items) == 1 and r.items[0].quantity == 1 and not r.items[0].who
            else [
                f"Checkout cart {r.cart}",
                f"Show the menu of {r.items[0].restaurant}",
            ],
        )

    async def added(self, r, before):
        """Say so when the dish opened or moved to a different cart."""
        if not r.items:
            return await self.done(r)
        new = r.cart != before.cart and before.items
        return await self.done(
            r,
            f"{r.items[0].restaurant} is a different restaurant, so this is in Cart {r.cart}. "
            f"Cart {before.cart} is unchanged."
            if new
            else f"Added to Cart {r.cart}.",
        )

    def present(self, items, head, dish=True, ranked=False, first=""):
        """Offer restaurants side by side, one best dish each."""
        found = deck.restaurants(
            items, self.account.taste(self.people), first, dish=dish, ranked=ranked
        )
        if dish:
            offers = [Offer(dish_id=c.dish.id, name=c.dish.name, restaurant_id=c.restaurant_id) for c in found]  # fmt: skip
            text = "\n".join(f"{n}. {c.dish.name} · {c.restaurant} · ₹{c.dish.price} · {c.eta} min · {c.rating}★" for n, c in enumerate(found, 1))  # fmt: skip
        else:
            offers = [Offer(name=c.restaurant, restaurant_id=c.restaurant_id) for c in found]  # fmt: skip
            text = "\n".join(f"{n}. {c.restaurant} · {c.cuisine} · {c.eta} min · {c.rating}★" for n, c in enumerate(found, 1))  # fmt: skip
        ask = "Which one would you like?"
        return Reply(
            text=f"{head}\n{text}\n{ask}",
            lead=f"{head} {ask}",
            cards=found,
            offers=offers,
        )

    async def menu(self, restaurant_id):
        r = await self.call("get_menu", restaurant_id=restaurant_id)
        place = r.restaurants[0]
        items = [
            i
            for i in r.items
            if not broken(self.limits.model_dump(), [i], i.price)
            and not any(w in i.name.lower() for w in self.limits.avoid)
        ]
        items.sort(key=lambda i: -i.rating)
        if not place.deliverable or not items:
            return Reply(text=f"{place.name}: {r.note or 'nothing there fits your limits.'} Which other one?")  # fmt: skip
        head = f"{place.name}, dishes that suit {names(self.people)}:"
        return Reply(
            text=f"{head}\n{describe(items[:8])}\nSay the number to add one.",
            lead=f"Here is the menu of {place.name}. Tap a dish to add it.",
            menu=place.id,
            offers=[Offer(dish_id=i.id, name=i.name, restaurant_id=place.id) for i in items[:8]],
        )  # fmt: skip

    @property
    def people(self):
        return self.account.serving()

    async def ask(self):
        """Answer a question. This path never writes. Returns None if it has no answer."""
        t = nlu.clean(self.turn.text)
        if re.search(rf"\b(?:{nlu.UNDO})\b", t):
            return Reply(
                text="I haven't changed anything. Say cancel my order, clear cart, remove the dosa or swap the dosa when you want that. "
                "An order can be cancelled until the restaurant starts preparing it."
            )
        if re.match(r".*\bhow\b.*\b(?:order|pay|work|use|track)\b", t):
            return Reply(text="Tell me a dish, budget or delivery time. I show a preview and order only after you say yes. Say track to follow an order. What would you like?")  # fmt: skip
        words = nlu.food_words(t)
        if not words and re.search(r"\b(?:my order|order|arrive|reach|deliver(?:ed|y)?)\b", t):  # fmt: skip
            return await self.command("track")
        cart = await self.call("view_cart")
        lines = [i for i in cart.items if all(w in i.name.lower() for w in words)]
        if not lines:
            return None
        return Reply(text=f"{about(lines)}\nYour cart is unchanged.")

    async def noted(self, cart):
        """A limit on its own ("no dairy", "keep it under 300") is not an order."""
        self.keep_limits()
        if cart.items:
            return await self.done(cart, "Noted.")
        return Reply(text="Noted. What would you like to eat?")

    async def unlimit(self):
        """Forget the stated price. Allergies and things to avoid stay."""
        limits = self.account.limits()
        limits.pop("max_price", None)
        self.account.keep_limits(limits)
        return Reply(text="Okay, no price limit on this cart. I still ask twice above your budget or ₹2,000.")  # fmt: skip

    async def command(self, name):
        """Handle a fixed command, or return None when it is ordinary language."""
        turn, call = self.turn, self.call
        if name in ("yes", "soft", "preview", "cart", "pay"):
            if not self.fixed and (name not in ("yes", "soft") or not turn.offers):
                self.account.refocus()
        if name == "soft":
            if turn.confirmation_id:
                reply = await self.show()
                reply.text = "I need a clear yes before I order.\n" + reply.text
                reply.lead = (
                    reply.lead and "I need a clear yes before I order. " + reply.lead
                )
                return reply
            name = "yes"  # Nothing to buy yet, so this can only accept an offer.
        if name == "yes":
            if turn.confirmation_id:
                r = await call(
                    "place_order",
                    confirmation_id=turn.confirmation_id,
                    payment_method=turn.payment,
                )
                if r.order:
                    text = f"Order {r.order.order_id} placed for ₹{r.order.total}, about {r.order.eta} min. {PAY[turn.payment]}, simulated. I'll keep you posted here."
                    waiting = [f"Cart {c.number} from {c.restaurant}, ₹{c.total}" for c in r.carts]  # fmt: skip
                    if waiting:
                        text += f" Still waiting: {'; '.join(waiting)}."
                    return Reply(
                        text=text,
                        result=r,
                        suggest=[
                            "Track my order",
                            *[f"Checkout cart {c.number}" for c in r.carts],
                        ],
                    )
                return Reply(text=second_check(r), result=r, payment=turn.payment)
            if len(turn.offers) == 1:
                return await self.take(turn.offers[0])
            if turn.offers:
                return Reply(
                    text="Which one? Say first, second or the dish name.",
                    offers=turn.offers,
                )
            if (await call("view_cart")).items:
                return await self.show()
            return Reply(text="Your cart is empty. What would you like to eat?")
        if name == "cancel_help":
            return Reply(text="Nothing was cancelled. To cancel, say cancel my order. That works until the restaurant starts preparing it.")  # fmt: skip
        if name == "no":
            return Reply(text=UNCHANGED + " You can edit your cart or ask for something else.")  # fmt: skip
        if name == "greet":
            return Reply(text="Hello! Tell me a dish, cuisine, budget or delivery time. What are you craving?")  # fmt: skip
        if name == "thanks":
            return Reply(text="Happy to help. Enjoy your meal!")
        if name == "track":
            r = await call("track_order")
            return Reply(text=f"Order {r.order.order_id} · {r.order.status}", result=r)
        if name == "cancel_order":
            return await self.cancel()
        if name == "clear":
            shared = self.account.sharing()
            r = await call("add_to_cart", dish_id="", action="clear")
            self.account.refocus()
            text = f"Cart {r.cart} is empty."
            if shared:
                text += " The group order has ended and its link is closed."
            return Reply(text=text, result=r)
        if name in ("cart", "preview"):
            r = await call("view_cart")
            if not r.items:
                return Reply(text="Your cart is empty. What would you like?", result=r)
            return await (self.show() if name == "preview" else self.done(r))
        if name == "pay":
            if not (await call("view_cart")).items:
                return Reply(text="Your cart is empty. What would you like?")
            return await self.show()
        if name == "usual":
            who = self.people if self.account.usual(self.people) else []
            usual = self.account.usual(who)
            if not usual:
                return Reply(text="You have no past orders yet. Which dish would you like?")  # fmt: skip
            if who != self.people or self.account.sharing() or self.account.holding():
                self.account.new_cart(who)
            for i in usual:
                r = await call("add_to_cart", dish_id=i.id, quantity=i.quantity)
                if not r.ok:
                    return Reply(text=f"I couldn't add your usual. {r.error}", result=r)
            return await self.done(r, f"Your usual from {usual[0].restaurant}:")

    async def cancel(self, match=lambda o: True):
        """Cancel one order. With several still open, ask which one."""
        early = [o for o in self.account.orders() if o.status in ("PLACED", "ACCEPTED")]
        found = [o for o in early if match(o)]
        if len(found) > 1:
            places = [o.items[0].restaurant for o in found]
            return Reply(
                text="Nothing cancelled yet. Which order: " + " or ".join(places) + "?",
                suggest=[f"Cancel my order from {x}" for x in places],
            )
        if found:
            order_id = found[0].order_id
        elif early:
            return Reply(text="I can't find that order. Nothing was cancelled.")
        else:
            order_id = (await self.call("track_order")).order.order_id
        r = await self.call("cancel_order", order_id=order_id)
        return Reply(text=f"Order {r.order.order_id} · {r.order.status}", result=r)

    async def take(self, offer):
        if any(w in offer.name.lower() for w in self.limits.avoid):
            return Reply(text=f"{offer.name} is something you asked to avoid. Pick another?", offers=self.turn.offers)  # fmt: skip
        # "The first one, two plates" names a quantity. "Add 2" picks the second option.
        if not offer.dish_id:
            return await self.menu(offer.restaurant_id)
        n = self.now.quantity if self.now.counted and self.now.quantity > 1 else offer.quantity  # fmt: skip
        if re.fullmatch(r"\D*\d\D*", self.turn.text) and not nlu.food_words(self.turn.text.lower()):  # fmt: skip
            n = offer.quantity
        before = await self.call("view_cart")
        dish = dishes.get(offer.dish_id)
        place = dish["restaurant_id"] if dish else ""
        return await self.added(await self.put(offer.dish_id, place, n), before)

    def picked(self, t):
        """Resolve "the second one" or a dish name against what was just shown."""
        offers = self.turn.offers
        if not offers:
            return None
        t = re.sub(rf"\bnot (?:the )?(?:{'|'.join(ORDINALS)})\b(?: one)?", " ", t)
        m = re.search(rf"\b({'|'.join(ORDINALS)})\b", t) or re.match(
            r"(?:(?:add|option|number|no\.?|order|pick|take)\s*)*#?([1-9])\b(?!\s+[a-z])",
            t,
        )
        if m:
            k = ORDINALS.get(m[1], int(m[1]) - 1 if m[1].isdecimal() else 0)
            return offers[k] if k < len(offers) else None
        if "last one" in t:
            return offers[-1]
        words = nlu.food_words(t)
        hits = [o for o in offers if words and all(w in o.name.lower() for w in words)]
        return hits[0] if hits and re.match(r"(?:add|order|get|the|i'?ll)\b", t) else None  # fmt: skip

    def targets(self, t, cart):
        """Cart lines the user means. A single-line cart needs no name."""
        words = nlu.food_words(t)
        mine = [i for i in cart.items if not i.who]  # Friends change their own dishes.
        if words:
            exact = [i for i in mine if all(w in i.name.lower() for w in words)]
            return exact or [i for i in mine if any(w in i.name.lower() for w in words)]
        return mine if len(mine) == 1 else []

    async def edit(self, t, cart):
        """Change the current cart, or return None when the text is a new request."""
        t = re.sub(r"^(?:(?:actually|please|yes|ok|okay|no|but|and|can you|could you|wait|instead|what about|how about)[ ,]+)+", "", t)  # fmt: skip
        which = Reply(text=WHICH)

        if re.search(r"(?:^|[,;.]\s*|\b(?:and|but|just|then|please|to|you|now)\s+)(?:remove|delete|drop|take out|hata(?: do|o)?|nikal(?: do|o)?)\b", t):  # fmt: skip
            hit = self.targets(t, cart)
            words = nlu.food_words(t)
            theirs = [i for i in cart.items if i.who and words and all(w in i.name.lower() for w in words)]  # fmt: skip
            if theirs and not hit:
                return Reply(text=f"{theirs[0].name} was added by {theirs[0].who}. You can remove it under Group order in the cart. Your cart is unchanged.")  # fmt: skip
            if len(hit) != 1 or (not nlu.food_words(t) and not re.search(r"\b(?:it|that|this)\b", t)):  # fmt: skip
                return which
            old, plan = hit[0], extract(t)
            if plan.counted and plan.quantity < old.quantity:
                return await self.resize(cart, old, old.quantity - plan.quantity)
            r = await self.call("add_to_cart", dish_id=old.id, action="remove")
            return await self.done(r, "Removed." if r.items else f"Removed. Cart {r.cart} is empty.")  # fmt: skip

        swap = re.search(r"\b(?:swap|replace|exchange|badal(?: do|o)?)\b|\bchange\b.*\b(?:to|for|with)\b", t)  # fmt: skip
        relative = re.match(
            r"(?:(?:make it|something|a|an|bit|little|thoda|get|want|i want|give me|find|slightly|any)\s+)*"
            r"(less spicy|milder|kam (?:teekha|tikha|spicy)|spicier|more spicy|aur teekha|cheaper|sasta|faster|quicker|jaldi(?: wala)?$)(?:\b|$)",
            t,
        )
        other = re.search(r"\b(?:something else|another option|different (?:one|dish)|kuch aur)\b", t)  # fmt: skip

        resize = re.search(r"\b(?:make (?:it|that|them|this|the)|change (?:it |the )?(?:quantity )?to|increase|decrease|reduce|quantity|double|(?:one|\d+|two|three) (?:more|less|extra)|ek aur|kar do|(?:\d+|two|three|four|five|six) of (?:them|it|those|these))\b", t)  # fmt: skip
        if resize and not relative and not (swap and nlu.food_words(t)):
            plan = extract(t)
            named = nlu.food_words(t)
            hit = self.targets(t, cart)
            if named and not hit:
                return None  # "two more idli" when there is no idli yet.
            if len(hit) != 1:
                return which
            old = hit[0]
            if "double" in t:
                n = old.quantity * 2
            elif re.search(r"\b(?:more|extra|ek aur)\b", t):
                n = old.quantity + plan.quantity
            elif re.search(r"\b(?:less|fewer)\b", t):
                n = old.quantity - plan.quantity
            elif plan.counted:
                n = plan.quantity
            else:
                return Reply(text="How many portions?")
            return await self.resize(cart, old, n)

        if swap or other or (relative and not nlu.food_words(t)):
            source, _, wish = re.sub(r"\b(?:for|with|to)\b", "\0", t).partition("\0")
            hit = self.targets(source if wish else t, cart)
            if len(hit) != 1:
                return which
            return await self.swap(cart, hit[0], wish or t)
        return None

    async def resize(self, cart, old, n):
        if not 1 <= n <= 99:
            return Reply(text="I can do 1 to 99 portions of a dish. How many would you like?")  # fmt: skip
        total = cart.total + (n - old.quantity) * old.price
        if self.now.each:  # "Make it two, under 300 each" prices the new quantity.
            self.limits.max_price = self.now.max_price // self.now.quantity * n
        if n > old.quantity and total > self.limits.max_price:
            return Reply(
                text=f"That would be ₹{total}, over your requested budget of ₹{self.limits.max_price}. Cart unchanged. Choose a smaller quantity?"
            )
        return await self.done(
            await self.call("add_to_cart", dish_id=old.id, quantity=n, action="set")
        )

    async def swap(self, cart, old, wish):
        plan = merge(extract(wish), self.prior)
        if re.search(r"\b(?:less spicy|milder|kam)\b", wish):
            plan.min_spice, plan.max_spice = 0, old.spice_level - 1
        elif re.search(r"\b(?:spicier|more spicy|aur teekha)\b", wish):
            plan.min_spice, plan.max_spice = old.spice_level + 1, 5
        if plan.max_spice < 0 or plan.min_spice > 5:
            return Reply(text=f"{old.name} is already at that end of the spice scale. Keep it?")  # fmt: skip
        rest = cart.total - old.price * old.quantity
        cap = (min(plan.max_price, max(self.p.budget, cart.total)) - rest) // old.quantity  # fmt: skip
        if re.search(r"\b(?:cheaper|sasta)\b", wish):
            cap = min(cap, old.price - 1)
        if re.search(r"\b(?:faster|quicker|jaldi(?: wala)?$)(?:\b|$)", wish):
            plan.max_eta = min(plan.max_eta, old.eta - 1)
        extra = {"restaurant_id": old.restaurant_id} if len(cart.items) > 1 or self.account.sharing() else {}  # fmt: skip
        held = {i.id for i in cart.items if not i.who}
        found = [i for i in await self.find(plan, cap, **extra) if i.id not in held]
        if not found:
            return Reply(text=f"I found no suitable swap for {old.name}. Keep it?")
        r = await self.call(
            "add_to_cart",
            action="replace",
            replace_id=old.id,
            dish_id=found[0].id,
            quantity=old.quantity,
        )
        return await self.done(r, f"Swapped {old.name} for {found[0].name}.")

    async def browse(self, t):
        if self.now.max_price < NO_CAP and not self.fixed:
            held = await self.call("view_cart")
            if held.items and held.total >= self.now.max_price:
                # The new limit is for something else, not for food already chosen.
                self.account.new_cart(self.people)
        plan = merge(extract(t), Plan(**self.browsing_limits()))
        self.account.keep_limits({**self.account.limits(), **self.browsing_limits()})
        if plan.restaurant_name and not plan.query:
            r = await self.call("search_restaurants", restaurant_name=plan.restaurant_name, limit=1)  # fmt: skip
            if r.restaurants:
                return await self.menu(r.restaurants[0].id)
        cart = await self.call("view_cart")
        first = cart.items[0].restaurant_id if cart.items else ""
        listing = not plan.query and re.search(r"\brestaurants?\b|\bopen\b|\bplaces\b", t)  # fmt: skip
        if listing:  # "Kitchen" and "house" are part of names, not dishes.
            plan.max_eta = min(plan.max_eta, 10000)
        ranked = plan.sort != "rating"
        cap = min(plan.max_price, NO_CAP if listing else self.p.budget)
        items = await self.find(plan, cap, limit=500)
        near = f"to {self.p.address}"
        if items:
            what = f" with {plan.query}" if plan.query else ""
            if plan.max_eta < 10000:
                what += f" within {plan.max_eta} min {near}"
            n = len({i.restaurant_id for i in items})
            count = "1 place" if n == 1 else f"{n} places"
            lead = (
                f"{count}{what}{' in ' + self.p.city if plan.max_eta == 10000 else ''}."
            )
            if n > 8:
                lead += " Here are the best 8."
            return self.present(items, lead, not listing, ranked, first)
        return await self.slower(plan, cap) or await self.alternative(
            plan, min(plan.max_price, NO_CAP), self.p.budget, cart, {}
        )

    def browsing_limits(self):
        """Looking around keeps a price and exclusions. A diet or time belongs to one question."""
        kept = Limits(
            max_price=self.limits.max_price,
            exclude=self.limits.exclude,
            avoid=self.limits.avoid,
        )
        return kept.model_dump(exclude_defaults=True)

    async def slower(self, plan, cap, **extra):
        """Nothing arrives in time, so show what comes soonest instead of nothing."""
        if plan.max_eta == 10000:
            return None
        relaxed = plan.model_copy(update={"max_eta": 10000, "sort": "eta"})
        items = await self.find(relaxed, cap, limit=500, **extra)
        if not items:
            return None
        what = plan.query or "food"
        head = f"I can't get {what} to {self.p.address} in {plan.max_eta} min. The quickest takes {items[0].eta} min."
        reply = self.present(items, head, ranked=True)
        if self.p.lat is None:
            reply.notice = "I'm measuring from the city centre. Set your location for real times."  # fmt: skip
            reply.suggest = ["Set my location"]
        return reply

    async def order(self, t, cart):
        joiner, plans = nlu.split_dishes(t)
        plans = [merge(x, self.prior) for x in plans]
        plan = plans[0]
        if plan.clarify and not plan.surprise:
            return Reply(text=UNCLEAR, suggest=STARTERS)
        if max(x.quantity for x in plans) > 99:
            return Reply(text="I can do up to 99 portions of a dish. How many would you like?")  # fmt: skip
        if plan.restaurant_name and not plan.query and not plan.surprise:
            return await self.browse(t)
        stated = (
            plan.max_price - cart.total
        )  # A limit the user stated is never crossed.
        budget = (
            self.p.budget - cart.total
        )  # The profile budget only needs a second yes.
        if cart.items and stated <= 0:
            return Reply(text=f"Your limit of ₹{plan.max_price} covers the whole cart, which is already ₹{cart.total}. Cart unchanged. Would you like a swap instead?")  # fmt: skip

        # The current cart's restaurant comes first. If it can't help, another cart can.
        scopes = [(stated, budget, {})]
        if cart.items:
            here = {"restaurant_id": cart.items[0].restaurant_id}
            scopes = [(stated, budget, here)]
            if not self.fixed:
                scopes.append((plan.max_price, self.p.budget, {}))
        for stated, budget, extra in scopes:
            if joiner == "and":
                reply = await self.several(plans, stated, budget, extra, cart)
                if reply:
                    return reply
                continue
            for option in plans:
                caps = [min(stated, budget) // option.quantity]
                if stated > budget:
                    caps.append(stated // option.quantity)
                for cap in caps:
                    found = await self.find(option, cap, **extra) if cap > 0 else []
                    if found:
                        i = self.favourite(found) if option.surprise else found[0]
                        r = await self.put(i.id, i.restaurant_id, option.quantity)
                        return await self.added(r, cart)
        if joiner == "and":
            return await self.apart(plans, plan.max_price)
        slower = await self.slower(plan, max(1, stated) // plan.quantity, **extra)
        return slower or await self.alternative(plan, stated, budget, cart, extra)

    def favourite(self, items):
        """For "surprise me": a well rated dish of a kind these people have liked before."""
        taste = self.account.taste(self.people)
        liked = [i for i in items if i.cuisine in taste["cuisines"][:2]]
        return (liked or items)[0]

    async def several(self, plans, stated, budget, extra, cart):
        """Find one restaurant that serves every requested dish. None if there isn't one."""
        by_place = []
        for x in plans:
            groups = {}
            for i in await self.find(x, max(1, stated), **extra):
                groups.setdefault(i.restaurant_id, i)
            by_place.append(groups)
        shared = set.intersection(*(set(g) for g in by_place))

        def total(rid):
            return sum(g[rid].price * x.quantity for g, x in zip(by_place, plans))

        shared = [r for r in shared if total(r) <= stated]
        if not shared:
            return None
        best = min(
            shared,
            key=lambda r: (total(r) > budget, -sum(g[r].rating for g in by_place), r),
        )
        for g, x in zip(by_place, plans):
            r = await self.put(g[best].id, best, x.quantity)
        return await self.added(r, cart)

    async def apart(self, plans, stated):
        """No restaurant has all the dishes, so offer the best place for each."""
        wanted = " and ".join(x.query for x in plans)
        items = []
        for x in plans:
            found = await self.find(x, stated // x.quantity)
            items += [i for i in found if i.restaurant_id not in {o.restaurant_id for o in items}][:1]  # fmt: skip
        head = f"No single restaurant can deliver {wanted} within your limits. Nothing added."
        if len(items) < len(plans):
            return Reply(text=head + " Which dish matters most?")
        self.keep_limits()
        return self.present(items, head + " These are the best places for each, as separate carts.", ranked=True)  # fmt: skip

    async def alternative(self, plan, stated, budget, cart, extra):
        """Offer, never add, a different dish when the requested one is unavailable."""
        if self.fixed and cart.items and await self.find(plan, max(1, plan.max_price) // plan.quantity):  # fmt: skip
            return Reply(
                text=f"Cart {cart.cart} is from {cart.items[0].restaurant}, which has no match within your limits. "
                "Nothing added. Should I use another cart?",
                suggest=["Start a new cart"],
            )
        wanted = " ".join([plan.query or plan.cuisine or plan.restaurant_name]).strip()
        lead = f"No match for {wanted} " if wanted else "No match "
        lead += f"in {self.p.city} that fits your diet, allergies and other limits."
        capped = plan.max_price < NO_CAP
        if capped:
            lead = lead[:-1] + f", such as under ₹{plan.max_price + 1}."
        broad = plan.model_copy(update={"query": "", "cuisine": "", "restaurant_name": "", "nonveg": False})  # fmt: skip
        # Prefer something close to the request before falling back to anything safe.
        tries = [broad.model_copy(update={"query": w}) for w in reversed(plan.query.split())]  # fmt: skip
        for x in [*tries, broad]:
            cap = min(stated, max(budget, 0) if plan.quantity == 1 else stated)
            found = await self.find(x, max(cap, 0) // plan.quantity, **extra)
            if found:
                i, n = found[0], plan.quantity
                cost = i.price * n
                price = f"₹{i.price}" if n == 1 else f"₹{i.price} each, ₹{cost} for {n}"
                warn = " That is above ₹2,000, so I would confirm it with you twice." if cost > 2000 else ""  # fmt: skip
                text = f"{lead} The closest I can offer is {i.name} at {i.restaurant} for {price}.{warn} Nothing added. Would you like that instead?"
                return Reply(
                    text=text,
                    lead=text,
                    cards=deck.restaurants([i]),
                    offers=[Offer(dish_id=i.id, name=i.name, quantity=n, restaurant_id=i.restaurant_id)],
                    suggest=["No limit"] if capped else [],
                )  # fmt: skip
        return Reply(text=lead + " Would you like another dish?", suggest=["No limit"] if capped else [])  # fmt: skip

    def statement(self, t, cart):
        """Limits without a request. They must never add a dish."""
        n = self.now
        if n.query or n.cuisine or n.restaurant_name or n.nonveg or n.min_spice or n.max_spice < 5 or n.min_rating or n.sort != "rating" or n.counted:  # fmt: skip
            return False
        if not (n.exclude or n.avoid or n.diet or n.max_price < NO_CAP or n.max_eta < 10000):  # fmt: skip
            return False
        wants = r"\b(?:add|also|another|more|get|order|want|need|give|something|anything|food|meal|khana|lunch|dinner|breakfast|snack|delivery|find|show|suggest|recommend|options?|swap|replace|change|cheaper|else)\b"
        if re.search(wants, t):
            return False
        return bool(cart is True or cart.items) or not (n.diet or n.max_price < NO_CAP or n.max_eta < 10000)  # fmt: skip

    async def gate(self):
        """Checks that run before any action, with or without a model."""
        if self.now.unverifiable:
            return Reply(text=UNVERIFIABLE.format(self.now.unverifiable[0]))
        chosen = self.picked(nlu.clean(self.turn.text).rstrip(".!"))
        if chosen:
            return await self.take(chosen)

    async def unaided(self, reading, tried=False):
        """Finish a turn the model could not. A turn that only looks can never add a dish."""
        if not reading:
            reply = await self.reply()
        elif self.now.clarify and not tried:
            return Reply(text=UNCLEAR, suggest=STARTERS)
        else:
            reply = await self.browse(nlu.clean(self.turn.text).rstrip(".!"))
        if tried and self.now.clarify:  # We looked for something the parser does not know.
            lead = "I couldn't find exactly that on the menus here."
            reply.text = lead + " " + reply.text
            reply.lead = reply.lead and lead + " " + reply.lead
        return reply

    async def reply(self):
        t = nlu.clean(self.turn.text).rstrip(".!")
        plan = extract(t)
        if plan.unverifiable:
            return Reply(text=UNVERIFIABLE.format(plan.unverifiable[0]))
        if not self.fixed and re.match(r"(?:make (?:it|that)|remove|swap|replace|double)\b", t):  # fmt: skip
            self.account.refocus()
        cart = await self.call("view_cart")
        if self.turn.look:
            return (
                Reply(text=UNCLEAR, suggest=STARTERS)
                if plan.clarify
                else await self.browse(t)
            )
        if self.statement(t, cart):
            return await self.noted(cart)
        if re.fullmatch(nlu.NO_LIMIT, t):
            return await self.unlimit()
        if cart.items:
            edited = await self.edit(t, cart)
            if edited:
                return edited
        elif EDITS.match(t):
            return Reply(text=NOTHING)
        if cart.items and re.search(r"\b(?:remove|delete|drop)", t):
            return Reply(text=WHICH + " Your cart is unchanged.")
        if nlu.browsing(t):
            if plan.clarify and not re.search(r"\b(?:restaurants?|open|options|menu|recommend|suggest)", t):  # fmt: skip
                return Reply(text="I can help with food orders. Which dish or cuisine would you like?")  # fmt: skip
            return await self.browse(t)
        return await self.order(t, cart)
