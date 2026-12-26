"""Who the food is for, where it goes and which cart is meant, settled before any food talk.

Everything here is parsed from the user's own message. The model is not involved.
"""

import re

import groups
import nlu
import rules
from account import GUEST, ME, Place
from domain import PolicyError, allowed, cities, dishes, in_stock
from store import MAX_CARTS

FILLER = r"(?:(?:this|that|these|it|it's|its|is|are|was|cart|order|orders|food|one|the|an?|now|please|actually|sorry|no|yes|ok|okay|all|make|i|i'm|am|ordering|buying|want|to|today|tonight|lunch|dinner|breakfast)\s*)*"
EDIT = r"^(?:please |can you |could you )?(?:make|remove|delete|drop|swap|replace|change|double|increase|decrease|reduce)\b"
DIETS = {"veg": "vegetarian", "jain": "Jain", "eggetarian": "eggetarian", "nonveg": "non-vegetarian"}  # fmt: skip
# One clause about the user and nothing else: no dish, person or request in it.
MY_ALLERGY = r"(?:(?:btw|by the way|also|oh|and),? )?(?:i am|i'm|im|i have|i've|i can't|i cannot)(?: (?!want\b|need\b|order|get\b|show|give|find|some|any|for\b|but\b|so\b|then\b)[a-z']+,?)+[.! ]*"
DIVIDE = re.compile(
    r"\b(?P<n>one|two|three|four|\d) (?:of (?:them|those|these) )?(?:is|are) for (?P<who>(?:my )?[^\W\d_]+(?: [A-Z][a-z]+)?)[ ,.;]*(?:(?:and|so|please) )*"
    r"(?:(?:make|change|swap|switch) (?:theirs|his|hers|her|their one|that one|that|it)(?: to| for| into)?(?: an?)? (?P<wish>.+))?$",
    re.I,
)
CLEAR_ALL = r"(?:clear|empty|delete|remove) (?:(?:all|both)(?: of)?(?: my| the)? carts|everything in all carts)"


class Setting:
    def __init__(self, turn, call, account):
        self.turn, self.call, self.account = turn, call, account
        self.notes = []  # Things saved or changed on the way, told to the user first.
        self.fixed = False
        self.command = None
        self.talk = None  # The conversation, once a message is read as one about food.

    async def settle(self):
        """Prepare turn.text for the food controller, or answer the whole message."""
        turn = self.turn
        self.asking = nlu.question(turn.text)
        reply = self.pending() or self.facts()
        if reply:
            return reply
        said = nlu.intent(turn.text)
        if said not in ("no", "yes", "soft"):
            turn.look = turn.look or nlu.looking(turn.text)
            wanted = nlu.affirmative(turn.text)
            if not wanted:
                return self.kept()
            turn.text = wanted[:800]
        elif not nlu.cart_named(turn.text)[0]:
            return None
        return self.memory() or self.group() or self.divide() or self.place() or await self.cart() or self.people()

    def kept(self):
        """ "Don't cancel my order": say what is still there, because nothing was done."""
        t = nlu.clean(self.turn.text)
        last = next(iter(self.account.orders()), None)
        if re.search(r"\bcancel\b", t) and last and last.status not in ("DELIVERED", "CANCELLED"):
            return rules.Reply(text=f"Okay, your order {last.order_id} is still active.", kind="active")
        cart = next((c for c in self.account.carts() if c["active"]), None)
        words = nlu.food_words(t)
        lines = [i for i in cart["items"] if words and all(w in i["name"].lower() for w in words)] if cart else []
        if lines:
            return rules.Reply(text=f"Okay. {lines[0]['quantity']} × {lines[0]['name']} is still in your cart. Nothing changed.", kind="kept")
        if cart and cart["quantity"]:
            return rules.Reply(text=f"Okay, I've left your cart as it was: {cart['quantity']} item{'s' * (cart['quantity'] > 1)}, ₹{cart['total']}. Nothing was ordered.", kind="kept")
        return rules.Reply(text=rules.UNCHANGED + " What would you like?", kind="kept")

    # People

    def describe(self, name, person):
        what = [DIETS[person["diet"]]] if person["diet"] else []
        what += ["no " + a.replace("_", " ") for a in person["allergens"]]
        return f"{name}: {', '.join(what)}"

    def ask(self, names, text):
        name = names[0]
        whom = "them" if name == GUEST else name
        known = self.account.people()
        key = nlu.known_name(name, known)
        if key and name != GUEST and known[key]["allergens"]:
            listed = ", ".join(known[key]["allergens"]).replace("_", " ")
            return rules.Reply(
                text=f"What does {name} eat? I already have these allergies: {listed}.",
                suggest=["Vegetarian", "Non-veg", "Jain"],
                pending=rules.Pending(names=names, text=text[:800]),
            )
        return rules.Reply(
            text=f"What does {'your guest' if name == GUEST else name} eat, and any allergies? I'll check every dish for {whom}, not for you.",
            suggest=["Vegetarian, no allergies", "Non-veg, no allergies", "Same as me"],
            pending=rules.Pending(names=names, text=text[:800]),
        )

    def pending(self):
        """The message may answer "what does Mom eat?". Anything else drops the question."""
        turn = self.turn
        if not turn.pending or not turn.pending.names or not (said := nlu.answer(turn.text)):
            return None
        diet, allergens, same = said
        name = turn.pending.names[0]
        if same:
            me = self.account.profile()
            diet, allergens = me.diet, me.allergens
        person, removed = self.account.save_person(
            name, diet or self.account.profile().diet, allergens
        )
        self.saved(name, person, removed, assumed=not diet)
        turn.confirmation_id = ""
        rest = [n for n in turn.pending.names[1:] if n != ME and self.unknown(n)]
        if rest:
            return self.ask(rest, turn.pending.text)
        turn.text = turn.pending.text
        turn.offers = []
        self.answered = True
        return None

    def unknown(self, name):
        """True until the user has said what this person eats."""
        known = self.account.people()
        key = nlu.known_name(name, known)
        return not key or not known[key]["diet"]

    def saved(self, name, person, removed, assumed=False):
        note = f"Saved {self.describe(name, person.model_dump())}{'' if person.allergens else ', no allergies' if person.diet else ''}."
        if assumed:
            note += " I assumed your own diet, so tell me if that's wrong."
        if removed:
            note += f" Removed {', '.join(removed)} from the cart."
        self.notes.append(note)

    def facts(self):
        """Save stated allergies and diets to the right person before anything else runs."""
        turn = self.turn
        text = turn.text
        if not self.asking and not turn.pending:
            known = self.account.people()
            named = nlu.eaters(text, known)[0] or self.account.serving()
            found, unknown, rest = nlu.facts(text, known, named)
            if unknown:
                return rules.Reply(text=rules.UNVERIFIABLE.format(unknown[0]))
            avoid = []
            for name, diet, allergens in found:
                avoid += allergens
                if name:
                    person, removed = self.account.save_person(name, diet, allergens)
                    self.saved(name, person, removed, assumed=False)
                    turn.confirmation_id = ""
                elif allergens:
                    self.notes.append("I'll keep that out of this cart only. Tell me who it is and I'll remember it.")  # fmt: skip
            if found and not rest and all(name for name, *_ in found):
                self.notes, note = [], " ".join(self.notes)
                who = rules.names(list(dict.fromkeys(n for n, *_ in found)))
                return rules.Reply(
                    text=f"{note} I'll use this whenever you order for {who}. Your own profile is unchanged.",
                    suggest=[f"Order dinner for {who}"],
                )
            if found:
                # Someone mentioned in passing may be eating too, so this basket avoids it.
                without = " ".join("no " + a.replace("_", " ") for a in avoid)
                text = turn.text = tidy(f"{rest} {without}")

        mine, _ = nlu.allergies(text)
        if set(mine) - set(self.account.profile().allergens):
            if self.asking and not re.search(r"\bi\b|\bi'm\b|\bmy\b", nlu.clean(text)):
                return None
            removed = self.account.add_allergies(mine)
            turn.confirmation_id = ""
            note = f"Saved {', '.join(mine).replace('_', ' ')} to your allergies."
            if removed:
                note += f" Removed {', '.join(removed)} from your cart."
            serving = self.account.serving()
            if (
                serving
                and ME not in serving
                and re.fullmatch(MY_ALLERGY, nlu.clean(text))
            ):
                # The user's own allergy is not a limit on a cart they fill for someone else.
                who = rules.names(serving)
                return rules.Reply(
                    text=f"{note} This cart is for {who}, so it's unchanged."
                )
            self.notes.append(note)
        return None

    def people(self):
        """ "For Mom" uses Mom's profile and her own cart."""
        turn = self.turn
        if self.asking:
            return None
        known = self.account.people()
        names, rest = nlu.eaters(turn.text, known)
        now = self.account.serving()
        if names is None or re.search(EDIT, nlu.clean(rest)) or nlu.intent(rest):
            return None
        if names == [ME] and not now:
            return None
        handover = bool(re.fullmatch(FILLER, nlu.clean(rest)))
        fresh = getattr(self, "answered", False)
        missing = [
            n
            for n in names
            if n != ME and (self.unknown(n) or n == GUEST and not fresh)
        ]
        if missing:
            text = turn.text
            if handover and turn.context and not self.account.holding():
                # "This is for someone else" repeats the request that led here.
                asked = turn.context[-1].question
                if nlu.extract(asked).query or nlu.choosing(asked):
                    text = f"{asked} for {rules_names(names)}"
            return self.ask(missing, text)
        number, removed = self.account.serve(names, keep_dishes=handover)
        turn.confirmation_id = ""
        known = self.account.people()
        who = rules.names([n for n in names])
        rows = [self.describe(n, known[nlu.known_name(n, known)]) for n in names if n != ME]  # fmt: skip
        note = f"Cart {number} is for {who}."
        if rows and not self.notes:
            note += " " + "; ".join(rows) + "."
        if removed:
            note += f" Removed {', '.join(removed)}."
        self.notes.append(note)
        turn.text = rest
        if handover:
            self.command = lambda talk: self.after_handover(talk)
        return None

    async def after_handover(self, talk):
        r = await self.call("view_cart")
        if r.items:
            return await talk.done(r)
        return rules.Reply(text="What would you like?", suggest=["Show me what's open", "My usual"])  # fmt: skip

    # Memory questions

    def memory(self):
        t = nlu.clean(self.turn.text)
        if re.search(r"\bwhat (?:do|did) you (?:remember|know)\b|\b(?:my|saved) (?:preferences|allergies|people)\b|\bwho do you remember\b", t):  # fmt: skip
            me = self.account.profile().model_dump()
            rows = [self.describe("You", me)]
            rows += [self.describe(n, p) for n, p in self.account.people().items()]
            taste = self.account.taste()
            wishes = self.account.prefs()
            if wishes.get("spice"):
                rows.append(f"You like {wishes['spice']} food")
            if taste["orders"] and not wishes.get("quiet"):
                rows.append(f"You often order {', '.join(taste['dishes'][:2])}")
            return rules.Reply(text="Here is what I remember.\n" + "\n".join(rows), open="memory")  # fmt: skip
        if re.search(r"^(?:please )?(?:forget|stop remembering|delete)\b.*\b(?:allerg|diet|preference|memory|profile)|^(?:please )?forget ", t):  # fmt: skip
            if not re.fullmatch(nlu.NO_LIMIT, t):
                return rules.Reply(
                    text="I don't remove allergies or people from chat, so a slip can't undo one. Change them in What Genie remembers.",
                    open="memory",
                )

    # Friends

    def divide(self):
        """ "One is for my friend, make theirs idli": split a line and check each eater alone."""
        turn = self.turn
        m = DIVIDE.search(turn.text.strip().rstrip(".!"))
        if not m or self.asking:
            return None
        known = self.account.people()
        name = nlu.who(m["who"], known)
        if not name or name == ME:
            return None
        if self.unknown(name):
            return self.ask([name], turn.text)
        name = nlu.known_name(name, known)
        n = nlu.NUMBERS.get(m["n"].lower()) or int(m["n"])
        cart = next(c for c in self.account.carts() if c["active"])
        lines = [i for i in cart["items"] if i["quantity"] >= n]
        if len(lines) != 1:
            return rules.Reply(text="Which dish is for " + name + "? Your cart is unchanged.")
        old, eats = lines[0], known[name]
        wish = nlu.food_words(nlu.clean(m["wish"] or "")) or None
        options = [
            d for d in dishes.values()
            if d["restaurant_id"] == cart["restaurant_id"] and in_stock(d)
            and (all(w in d["name"].lower() for w in wish) if wish else d["id"] == old["id"])
            and allowed(d, eats["diet"], eats["allergens"])
        ]  # fmt: skip
        if not options:
            what = " ".join(wish) if wish else old["name"]
            return rules.Reply(text=f"{cart['restaurant']} has no {what} that suits {name}. Your cart is unchanged. Something else for {name}?")
        best = min(options, key=lambda d: (len(d["name"]), -d["rating"], d["price"], d["id"]))
        seat = groups.Seat(name=name, diet=eats["diet"], allergens=eats["allergens"], dish_id=best["id"], quantity=n)
        r = groups.hand_over(self.account.uid, old["id"], n, seat)
        return rules.Reply(text=f"Done. Each dish is checked for the person eating it.\n{rules.summary(r)}", result=r)

    def group(self):
        """Only opens the panel. The host creates the link with a button."""
        t = nlu.clean(self.turn.text).rstrip(".!? ")
        if self.asking:
            if not re.search(r"\bgroup (?:order|cart)|\b(?:with|invite) (?:my |our )?friends\b", t):  # fmt: skip
                return None
            return rules.Reply(text="Pick a restaurant, then press Order with friends in its menu or in your cart. You get a link to share. Friends add their own dishes, I check each person's diet and allergies, and only you can place the order.")  # fmt: skip
        if not nlu.full(nlu.GROUP, t):
            return None
        if self.account.sharing() or self.account.holding():
            return rules.Reply(text="Here is your group order. Share the link and your friends can add their own dishes.", open="group")  # fmt: skip
        return rules.Reply(text="Pick a restaurant first. Open its menu and press Order with friends.", suggest=["Show me restaurants"])  # fmt: skip

    # Places

    def place(self):
        turn = self.turn
        text = turn.text
        p = self.account.profile()
        saved = [x["label"] for x in self.account.places()]
        t = nlu.clean(text)
        if re.search(r"\bwhere (?:are you delivering|is (?:it|this|my order) being delivered|will (?:it|you) deliver)|\bwhat(?:'s| is) my (?:location|address)|\bwhere am i\b|\bdo you know (?:where i am|my location)", t):  # fmt: skip
            return rules.Reply(
                text=f"I'm delivering to {p.address}, {p.city}."
                + ("" if p.lat is not None else " Times are measured from the city centre until you pick an area."),
                suggest=["Set my location"],
            )  # fmt: skip
        if re.search(r"\b(?:do|does) (?:you|twiggy) deliver\b|\bwhich cities\b", t):
            return rules.Reply(text="Twiggy delivers in " + ", ".join(cities) + ".", suggest=["Set my location"])  # fmt: skip
        if self.asking:
            return None
        move = nlu.destination(text, saved)
        if move:
            kind, spot, label, rest = move
            if kind == "unknown":
                if not spot:
                    return rules.Reply(text="Where should I deliver?", open="location")
                return rules.Reply(
                    text=f"I can't place {spot} on the map. Pick a city and area, and add the full address there.",
                    open="location",
                )
            place = (
                Place(city=spot[0], area=spot[1], address=label if spot[1] else "")
                if spot
                else Place(label=label)
            )
            had = turn.confirmation_id
            p, paused = self.account.move(place)
            turn.confirmation_id = ""
            turn.offers = []
            rest = "" if re.fullmatch(r"(?:yes|yeah|ok|okay|sure|but|actually|please|instead|no|now|and|then|[ ,.])*", rest, re.I) else rest
            if had and not rest and self.account.holding():
                # The address is part of what was approved, so check and ask again.
                self.notes.append(moved(p, paused))
                turn.text = "checkout"
                self.command = lambda talk: talk.command("preview")
                return None
            self.notes.append(moved(p, paused))
            if not rest:
                note, self.notes = " ".join(self.notes), []
                return rules.Reply(text=note, suggest=["Show me what's open", "What's the fastest?"])  # fmt: skip
            turn.text = rest
            return None
        other = nlu.elsewhere(text, p.city)
        if other:
            name = ", ".join(x for x in (other[1], other[0]) if x)
            return rules.Reply(
                text=f"I'm set to deliver to {p.address}, {p.city}. Should I change that to {name}?",
                suggest=[f"Change my location to {name}"],
            )
        return None

    # Carts

    async def cart(self):
        turn = self.turn
        t = nlu.clean(turn.text).rstrip(".!? ")
        if nlu.commanded(CLEAR_ALL, t) and not self.asking:
            for c in self.account.carts():
                if c["quantity"]:
                    await self.call("add_to_cart", dish_id="", action="clear", cart=c["number"])  # fmt: skip
            return rules.Reply(text="All your carts are empty.")
        if re.search(r"\bcarts\b", t):
            return self.list_carts(t)

        n, rest = nlu.cart_named(turn.text)
        if n is None:
            if self.asking:
                return None
            m = re.fullmatch(rf"{nlu.LEAD}cancel {nlu.THE}order (?:from|of|at) (.+?)", t)  # fmt: skip
            if m:
                self.command = lambda talk: talk.cancel(
                    lambda o: o.items[0].restaurant.lower() == m[1]
                )
            return None
        low = nlu.clean(rest).rstrip(".!? ")
        turn.confirmation_id = ""  # Naming a cart always leads to a fresh preview.
        food = nlu.extract(rest)
        bare = bool(re.fullmatch(nlu.OPEN, low))
        if self.asking:
            if re.search(rf"\b(?:{nlu.UNDO})\b", low):
                return None
            r = await self.call("view_cart", **({} if n == "new" else {"cart": n}))
            text = rules.about(r.items) if r.items else f"Cart {r.cart} is empty."
            return rules.Reply(text=text + "\nYour carts are unchanged.")
        said = nlu.intent(rest)
        if n != "new" and said in ("cancel_order", "track"):
            return await self.order_of(n, said)
        if n == "new" or not self.exists(n):
            if n != "new" and (food.clarify or n > MAX_CARTS):
                raise PolicyError(f"There is no cart {n}.")
            number = self.account.new_cart(self.account.serving())
            if n not in ("new", number):
                self.notes.append(f"There was no Cart {n}, so I'm using Cart {number}.")
            names, _ = nlu.eaters(rest, self.account.people())
            if food.clarify and not food.surprise and names is None:
                return rules.Reply(text=f"Cart {number} is ready. What would you like in it?", suggest=["Show me what's open", "Surprise me"])  # fmt: skip
            self.fixed = True
            turn.text = rest
            return None
        self.account.use(n)
        self.fixed = True
        turn.offers = turn.offers if nlu.food_words(low) else []
        if nlu.full(nlu.BUY_CART, low) or said in ("yes", "soft", "preview") or nlu.paying(rest) and food.clarify:  # fmt: skip
            turn.payment = nlu.paying(rest) or turn.payment
            self.command = lambda talk: talk.command("preview")
            if not self.account.holding():
                return rules.Reply(text=f"Cart {n} is empty. What would you like?")
            return None
        if said == "clear" or nlu.full(rf"{nlu.LEAD}(?:delete|remove|empty|discard|cancel)", low):  # fmt: skip
            self.command = lambda talk: talk.command("clear")
            return None
        if bare or nlu.full(FILLER, low):
            self.command = lambda talk: talk.command("cart")
            return None
        turn.text = rest
        return None

    def exists(self, n):
        return any(c["number"] == n for c in self.account.carts())

    def list_carts(self, t):
        rows = [c for c in self.account.carts() if c["quantity"]]
        if not rows:
            return rules.Reply(text="Your carts are empty. What would you like?")
        text = "\n".join(
            f"Cart {c['number']}{' for ' + rules.names(c['people']) if c['people'] else ''} · {c['restaurant']} · "
            f"{c['quantity']} item{'s' * (c['quantity'] > 1)} · ₹{c['total']}"
            + (f" · on hold: {c['problem']}" if c["problem"] else "")
            for c in rows
        )
        lead = "I place one cart at a time. Which one first?\n" if re.search(r"\b(?:place|order|checkout|check out|pay|buy|confirm)\b", t) else ""  # fmt: skip
        return rules.Reply(
            text=lead + text,
            suggest=[f"Review cart {c['number']}" for c in rows if not c["problem"]],
        )

    async def order_of(self, n, said):
        """ "Cancel the order from cart 1" means that order, not simply the latest one."""
        if said == "cancel_order":
            talk = rules.Conversation(self.turn, self.account.eater(), self.call, self.account)  # fmt: skip
            talk.state = self.state
            found = [o for o in self.account.orders() if o.cart == n]
            latest = found[0].order_id if found else ""
            return await talk.cancel(lambda o: o.order_id == latest)
        order = next((o for o in self.account.orders() if o.cart == n), None)
        if not order:
            return rules.Reply(text=f"No order was placed from Cart {n}.")
        r = await self.call("track_order", order_id=order.order_id)
        return rules.Reply(text=f"Order {r.order.order_id} · {r.order.status}", result=r)  # fmt: skip


def tidy(t):
    return re.sub(r"\s+", " ", t).strip()


def rules_names(names):
    return " and ".join("someone else" if n == GUEST else n for n in names)


def moved(p, paused):
    text = f"Now delivering to {p.address}, {p.city}. Times are updated."
    if paused:
        carts = " and ".join(f"Cart {c.number}" for c in paused)
        verb = "is" if len(paused) == 1 else "are"
        text += (
            f" {carts} {verb} from {paused[0].city} and on hold until you switch back."
        )
    return text
