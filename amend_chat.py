"""Changes to a placed order by message: "add a dosa to my order", then a review, then a yes.

Every step goes through amendments.py, the same service as the buttons. Chat never writes to an
order itself, and an open review never pauses the deadline.
"""

import re
import time

import amendments
import answers
import nlu
import portions
import remarks_chat
import rules
from amendments import Line
from domain import Result, dishes
from remarks_chat import Remark, lines_for
from rules import Reply

ORDER = r"(?:my|the|that|this|our|mera|mere) (?:placed |last |latest |current |active |existing )?order"
PLACE = rf"(?! ?(?:\d+|an?|the|{'|'.join(portions.WORDS)}) )(?![a-z' ]*\bto\b)"  # "From two dosas to one" names no restaurant.
NAMED = re.compile(rf"\b(?:to|from|in|on|of|for)?\s*{ORDER}\b(?: (?:from|at|of) {PLACE}(?P<place>[a-z' ]+? ?\d*)(?=$|[,.;!?:]))?")
PLACED = re.compile(r"\b(?:placed|existing|active) order\b|\border (?:i|we) (?:just )?placed\b")
RENOTE = re.compile(r"\b(?:change|update|set|edit|make) (?:the |my )?(?:kitchen |cooking )?(?:notes?|remarks?|instructions?)\b(?P<on>.*?)\s*(?:\bto\b|:)\s*(?P<text>.+)$")
OPEN = re.compile(rf"^(?:please |can i |can you |could you |i want to |i need to |let me |help me )*(?:edit|change|modify|update|amend) {ORDER}(?: from {PLACE}[a-z' ]+ ?\d*)?(?: please)?$")
ADDRESS = re.compile(r"\b(?:change|update|edit|different|new|wrong)\b.*\b(?:address|location)\b")
VERB = r"\b(?:add|include|put|remove|delete|drop|take out|swap|replace|change|make|increase|decrease|reduce|double|one more|another|\d+ more|two more|halve|triple|instead of)\b"
# These change an order only together with an amount or a dish: "update my order to one dosa".
SOFTER = r"\b(?:set|update|edit|modify|keep|cut|lower|raise|only|just|want|need|less|fewer|twice|half|switch|convert|turn|kar do|karo|kardo|exactly)\b"
ADDS = r"\b(?:add|include|put|get|order|another|more|extra|also|want|need|aur)\b"
NUMBERED = r"\b(?:make|increase|decrease|reduce|double|more|another|change|quantity)\b"
# The whole order is to be one dish: "change my order to just one dosa", "keep only one dosa".
ONLY = re.compile(rf"\b(?:change|make|edit|update|modify|reduce|cut|set|turn|convert|switch) {ORDER}(?: down)?(?: to| into)?\b|\b(?:keep|want|need|have) (?:only|just)\b|\b(?:only|just) (?:keep|want|need)\b")


def active(talk):
    """Orders that can still be changed, newest first."""
    return [o for o in talk.account.orders() if o.edit_until and o.status == "PLACED" and time.time() < o.edit_until]


def changes(t):
    """True when a message asks for something to be different."""
    return bool(re.search(VERB, t) or re.search(SOFTER, t) and (portions.read(t) or nlu.food_words(t)))


def about(t):
    """With "my order" in it, a dish or a number is about that order. It never starts a new cart."""
    return bool(portions.read(t) or nlu.food_words(t)) and not re.search(rf"\b(?:like|same as|as in|after|before|besides|apart from) {ORDER}", t)


def until(order):
    return answers.clock(order.edit_until)


async def handle(talk, notes):
    """Anything about a placed order. Returns None when the message is about something else."""
    turn = talk.turn
    if amendments.is_ticket(turn.confirmation_id):
        if reply := await decide(talk):
            return reply
    t = nlu.clean(turn.text).strip(" .!?")
    orders = active(talk)
    named = NAMED.search(t)
    marks, rest = remarks_chat.read(turn.text)
    if orders and not talk.account.holding() and re.fullmatch(rf"(?:what(?:'s| is| all is) (?:there )?in|show|view|see) {ORDER}", t):
        return await answers.standing(talk)
    if not marks and (m := RENOTE.search(re.sub(r"\s+", " ", NAMED.sub(" ", t)))):
        marks, rest = [Remark("item", remarks_chat.written(m["text"]), nlu.food_words(m["on"]), "it")], ""
    if nlu.question(turn.text) or nlu.intent(turn.text) or (nlu.NEGATED.search(t) and not marks):
        return None
    holding = talk.account.holding()
    if holding and not PLACED.search(t) and not OPEN.match(t):
        return None  # "My order" is the cart as long as there is one.
    if named and ADDRESS.search(t) and orders:
        return Reply(text=f"The address of a placed order can't be changed here, because the price and time were checked for {orders[0].address}. You can cancel the order while it's still placed, and order again to the new address.", suggest=["Cancel my order", "Keep my order"])
    dropped = remarks_chat.DROP.search(t)
    wants = bool(marks or dropped or changes(t) or named and about(t))
    if not wants and not OPEN.match(t):
        return None
    if not orders:
        late = next(iter(talk.account.orders()), None)
        if named and late and late.status not in ("DELIVERED", "CANCELLED") and (OPEN.match(t) or changes(t)):
            state = late.status.replace("_", " ").lower()
            return Reply(text=f"The time to change that order is over. It is {state} and continues as you confirmed it. I can start a new order instead.", suggest=["Track my order", "Something new"])
        return None
    order, rest_t = pick(orders, t, named)
    if dropped and order:
        return await unnote(talk, order, amendments.draft_of(order), dropped)
    if not named and not order and not touches(orders, t, marks):
        return None
    if not order:
        hit = touching(orders, t, marks)
        if len(hit) != 1:
            return ask_which(talk, orders)
        order = hit[0]
    if not named and not touches([order], t, marks):
        return None
    if OPEN.match(t):
        return Reply(text=f"You can change your order from {order.items[0].restaurant} until {until(order)}. Tell me what to add, remove or note, or use the editor.", result=Result(order=order), open="order")
    return await propose(talk, order, amendments.draft_of(order), rest_t, marks, rest)


def pick(orders, t, named):
    """(the order that was meant or None, the text without the words that named it)."""
    place = (named and named["place"] or "").strip()
    found = [o for o in orders if (n := o.items[0].restaurant.lower()) and (n in t or place and n.startswith(place))]
    text = NAMED.sub(" ", t)
    for o in found:
        text = re.sub(rf"\b(?:from |at )?{re.escape(o.items[0].restaurant.lower())}\b", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" ,")
    if len(found) == 1:
        return found[0], text
    return (orders[0] if len(orders) == 1 else None), text


def touching(orders, t, marks):
    """The orders that hold the dish a message names."""
    words = nlu.food_words(t)
    return [o for o in orders if words and any(all(w in i.name.lower() for w in words) for i in o.items)]


def touches(orders, t, marks):
    """Without "my order", only words that fit a placed order may be about it."""
    if any(x.kind != "item" for x in marks):
        return True
    if touching(orders, t, marks):
        return not re.match(r"(?:please )?(?:add|order|get|i want)\b", t) or bool(marks)
    return not nlu.food_words(t) and bool(marks or re.search(r"\b(?:make it|(?:change|reduce|increase|decrease|set|cut) (?:it|that|the quantity)|remove (?:it|that)|double)\b", t))


def ask_which(talk, orders):
    names = [o.items[0].restaurant for o in orders]
    if len(set(names)) < len(names):  # The same restaurant twice, so its dishes tell them apart.
        names = [f"{o.items[0].restaurant} with {o.items[0].name}" for o in orders]
    talk.state["ask"] = {"do": "which order", "ids": [o.order_id for o in orders], "text": talk.turn.text[:400]}
    return Reply(text=f"Which order should I change: {' or '.join(names)}? Nothing has changed yet.", suggest=names)


async def chosen(ask, talk):
    """The answer to "which order?" finishes the request it was asked for."""
    t = nlu.clean(talk.turn.text).strip(" .!?")
    orders = [o for o in active(talk) if o.order_id in ask["ids"]]
    named = lambda o: f"{o.items[0].restaurant} with {o.items[0].name}".lower()  # noqa: E731
    hit = [o for o in orders if t in named(o) or o.items[0].restaurant.lower() in t and not t.count(" with ")]
    if len(hit) != 1 and (n := next((n for w, n in rules.ORDINALS.items() if re.search(rf"\b{w}\b", t)), None)) is not None:
        hit = orders[n : n + 1]
    if len(hit) != 1:
        return None
    talk.turn.text, order = ask["text"], hit[0]
    t = nlu.clean(ask["text"]).strip(" .!?")
    marks, rest = remarks_chat.read(ask["text"])
    if OPEN.match(t):
        return Reply(text=f"You can change your order from {order.items[0].restaurant} until {until(order)}. What should I add, remove or note?", result=Result(order=order), open="order")
    return await propose(talk, order, amendments.draft_of(order), pick([order], t, NAMED.search(t))[1], marks, rest)


# Building a draft


def flat(order, draft):
    """The draft as items with names, so the same matching works as in a cart."""
    known = {i.id: i for i in order.items}
    rows = []
    for n, x in enumerate(draft.items):
        base = known.get(x.dish_id)
        name = base.name if base else dishes[x.dish_id]["name"]
        rows.append(Named(n, x, name))
    return rows


class Named:
    """One line of a draft, shaped like an item in a cart."""

    who = None

    def __init__(self, n, x, name):
        self.line, self.x, self.name = str(n), x, name
        self.id, self.note, self.quantity = x.dish_id, x.note, x.quantity


async def propose(talk, order, draft, t, marks, rest):
    """Work out the new version of the order, then show what it would change."""
    for x in marks:
        if x.kind == "delivery":
            draft.delivery_note = x.text
        elif x.kind == "kitchen":
            draft.kitchen_note = x.text
        elif reply := note(talk, order, draft, x, rest):
            return reply
    if not marks or nlu.food_words(nlu.clean(rest)):
        text = NAMED.sub(" ", nlu.clean(rest)) if marks else t
        reply = await alter(talk, order, draft, re.sub(r"\s+", " ", text).strip(" ,."))
        if reply:
            return reply
        for x in marks:  # "Add a dosa to my order, extra spicy": the note is for the new dish.
            if x.kind == "item" and x.target == "new" and draft.items:
                draft.items[-1].note = x.text
    return await finish(talk, order, draft)


def note(talk, order, draft, x, rest):
    rows = flat(order, draft)
    if nlu.food_words(nlu.clean(rest)) and not x.words and re.search(r"\badd\b", nlu.clean(rest)):
        x.target = "new"
        return None
    if not x.words and x.target in ("", "it") and (named := nlu.food_words(nlu.clean(rest))):
        x.words = named if any(all(w in i.name.lower() for w in named) for i in rows) else []
    hit = lines_for(None, x, rows, talk.state.get("noted_line", ""))
    if not hit:
        return Reply(text=f"There's no {' '.join(x.words)} in that order. It is unchanged.")
    if len(hit) > 1 and x.target != "all":
        names = list(dict.fromkeys(remarks_chat.label(i) for i in hit))
        how = x.text[:1].lower() + x.text[1:]
        talk.state["ask"] = {"do": "order note", "id": order.order_id, "text": x.text, "some": x.some}
        return Reply(text=f"Which dish in the order should I note “{how}” for: {', '.join(names[:-1])} or {names[-1]}? Nothing has changed yet.", suggest=names[:4])
    for i in hit:
        if x.some and i.quantity > 1:
            i.x.quantity -= 1
            draft.items.insert(draft.items.index(i.x) + 1, Line(dish_id=i.id, quantity=1, note=x.text))
        else:
            i.x.note = x.text
    return None


async def unnote(talk, order, draft, m):
    """ "Remove the note" for an order. Without a dish or a kind, every kitchen note goes."""
    what = m["what"] + " " + m["on"]
    words = nlu.food_words(what)
    if re.search(r"\b(?:delivery|rider|bell)\b", what):
        draft.delivery_note = ""
    else:
        for i in flat(order, draft):
            if all(w in i.name.lower() for w in words):
                i.x.note = ""
        if not words:
            draft.kitchen_note = ""
    return await review(talk, order, draft)


async def noted(ask, talk):
    order = next((o for o in active(talk) if o.order_id == ask["id"]), None)
    words, target, some = remarks_chat.aim(nlu.clean(talk.turn.text))
    if not order or not (words or target):
        return None
    x = Remark("item", ask["text"], words, target, ask["some"] or some)
    draft = amendments.draft_of(order)
    return note(talk, order, draft, x, "") or await review(talk, order, draft)


def steps(t):
    """ "Remove one dosa and add an idli" is two changes. A clause without a verb takes the last one."""
    parts, head, out = portions.split(t), "", []
    if parts and nlu.food_words(parts[0]):
        return [t]
    if parts:
        t, head = parts[1], "make"
    clauses = [c.strip() for c in re.split(r"\s*(?:,|&|\+|\band\b|\bplus\b|\bthen\b|\balso\b)\s*", t) if c.strip()]
    if len(clauses) < 2 or not all(nlu.food_words(c) for c in clauses):
        return [t]
    for c in clauses:
        if m := re.search(VERB, c):
            head = m[0]
        out.append(c if m else f"{head} {c}")
    return out


async def alter(talk, order, draft, t, line=None):
    """Make every change the text asks for in the draft, or return a reply and change nothing."""
    todo = steps(t)
    if len(todo) == 1 or line is not None:
        return await step(talk, order, draft, t, line)
    kept = []
    for part in todo:
        before = [(x.dish_id, x.note) for x in draft.items]
        reply = await step(talk, order, draft, part, many=True)
        if reply:
            if talk.state.pop("ask", None):
                reply = Reply(text="I can't tell which dish each change is for. Tell me one change at a time. The order is unchanged.")
            return reply
        words = nlu.food_words(part)
        kept += [n for n, i in enumerate(flat(order, draft)) if all(w in i.name.lower() for w in words) or (i.id, i.note) not in before]
    return rest(talk, order, draft, sorted(set(kept)))


def rest(talk, order, draft, kept):
    """ "Change my order to a dosa" when there is more in it: ask what happens to the others."""
    rows = flat(order, draft)
    others = [i for n, i in enumerate(rows) if n not in kept]
    if not others or not ONLY.search(nlu.clean(talk.turn.text)):
        return None
    talk.state["ask"] = asking(order, draft, "rest", kept=kept)
    says = lambda some: rules.names([f"{i.quantity} × {remarks_chat.label(i)}" for i in some])  # noqa: E731
    return Reply(text=f"{says([rows[n] for n in kept])}, okay. Should {says(others)} stay in the order too? Nothing has changed yet.", suggest=["Yes, keep the rest", "No, only that"])


async def step(talk, order, draft, t, line=None, many=False):
    """Add, remove, swap or change a quantity in the draft. Returns a reply when it can't.

    line is the row that the user picked after "which dish?".
    """
    rows = flat(order, draft)
    plan, amount = nlu.extract(t), portions.read(t)
    parts = portions.split(t)
    old, new = parts or (t, "")
    words, wish = nlu.food_words(old), portions.names(new)
    fresh = bool(wish)
    if fresh and (same := [i for i in rows if all(w in i.name.lower() for w in wish)]):
        # "Change my order to one dosa" names the dish that is there, so only its number changes.
        if not words or any(all(w in i.name.lower() for w in words) for i in same):
            fresh, words = False, words if len(words) > len(wish) else wish
    if line is not None:
        mine = [rows[line]]
    else:
        mine = lines_for(None, Remark("item", "", words, "" if words else "it"), rows)
        mine = by_note(mine, t)
        if amount and amount.was and len(mine) > 1:
            mine = [i for i in mine if i.quantity == amount.was] or mine
    drop = re.search(r"\b(?:remove|delete|drop|take (?:out|off|away))\b", t)
    if words and not mine and (parts or drop or amount and not many and not re.search(ADDS, t)):
        theirs = [i for i in order.items if i.who and all(w in i.name.lower() for w in words)]
        if theirs:
            return Reply(text=f"{theirs[0].name} was added by {theirs[0].who}, so it can't be changed here. The order is unchanged.")
        return Reply(text=f"There's no {' '.join(words)} in that order. It is unchanged.")
    if fresh:
        if len(mine) != 1:
            return which(talk, order, draft, t, mine or rows)
        return await swapped(talk, order, draft, mine[0], old, new)
    if drop and not (amount and amount.how == "set"):
        if not words and re.search(r"\b(?:everything|all)\b", t):
            draft.items = []
            return None
        if len(mine) != 1:
            return which(talk, order, draft, t, mine or rows)
        resize(draft, mine[0], amount.of(mine[0].quantity) if amount else 0)
        return None
    if (parts or amount or re.search(NUMBERED, t)) and (mine or not words):
        if amount and amount.how == "times" and not words:
            for i in rows:
                resize(draft, i, amount.of(i.quantity))
            return None
        if len(mine) != 1:
            return which(talk, order, draft, t, mine or rows)
        if not amount:
            talk.state["ask"] = asking(order, draft, "count", line=int(mine[0].line))
            return Reply(text=f"How many portions of {mine[0].name} should it be? It's {mine[0].quantity} now, and the order is unchanged.", suggest=[str(n) for n in (1, 2, 3) if n != mine[0].quantity])
        resize(draft, mine[0], amount.of(mine[0].quantity))
        return rest(talk, order, draft, [int(mine[0].line)]) if amount.how == "set" and amount.n and not many else None
    found = await dish(talk, order, plan, t)
    if isinstance(found, Reply):
        return found
    draft.items.append(Line(dish_id=found.id, quantity=plan.quantity))
    return None


async def swapped(talk, order, draft, row, old, new):
    """Put another dish, or another size of the same dish, in the place of a line."""
    wish = nlu.extract(new)
    if not nlu.food_words(new):  # "Make it large" keeps the dish.
        wish.query = " ".join([rules.base(row.name), *portions.names(new)])
    found = await dish(talk, order, wish, new)
    if isinstance(found, Reply):
        return found
    some, n = portions.count(old), portions.count(new)
    note = row.note if rules.base(found.name) == rules.base(row.name) else ""
    if 0 < some < row.quantity:  # "Swap one dosa for an idli" leaves the other dosa.
        row.x.quantity -= some
        draft.items.insert(draft.items.index(row.x) + 1, Line(dish_id=found.id, quantity=min(n or some, 99), note=note))
    else:
        row.x.dish_id, row.x.note, row.x.quantity = found.id, note, min(n or row.quantity, 99)
    return None


def resize(draft, row, n):
    row.x.quantity = min(max(n, 1), 99)
    if n < 1:
        draft.items = [i for i in draft.items if i is not row.x]


def by_note(rows, t):
    """ "The mild one" is the line with that note, when there are several."""
    hit = [i for i in rows if i.note and i.note.lower() in t]
    return hit if len(rows) > 1 and hit else rows


# Questions about a change. The answer finishes the request it was asked for.


def asking(order, draft, kind, **more):
    return {"do": "order change", "kind": kind, "id": order.order_id, "revision": order.revision, "draft": draft.model_dump(), **more}


def which(talk, order, draft, t, rows):
    names = list(dict.fromkeys(remarks_chat.label(i) for i in rows))
    talk.state["ask"] = asking(order, draft, "line", text=t[:400], lines=[int(i.line) for i in rows])
    return Reply(text=f"Which dish in that order should I change: {' or '.join(names)}? The order is unchanged.", suggest=names[:4])


async def answered(ask, talk):
    """The answer to "which dish?", "how many?" or "should the rest stay?"."""
    order = next((o for o in active(talk) if o.order_id == ask["id"] and o.revision == ask["revision"]), None)
    if not order or nlu.question(talk.turn.text):
        return None
    draft, t = amendments.Draft(**ask["draft"]), nlu.clean(talk.turn.text).strip(" .!?")
    rows = flat(order, draft)
    if ask["kind"] == "rest":
        if re.match(r"(?:yes|yeah|yep|sure|ok|okay|haan|keep|leave)\b", t) or re.search(r"\b(?:too|as well|keep (?:it|them|the rest|both))\b", t):
            return await finish(talk, order, draft)
        if re.match(r"(?:no|nah|nope|nahi|only|just|remove|drop|delete)\b", t):
            draft.items = [draft.items[n] for n in ask["kept"]]
            return await finish(talk, order, draft)
        return None
    if ask["kind"] == "count":
        amount = portions.read(t)
        if not amount or nlu.food_words(t) and not all(w in rows[ask["line"]].name.lower() for w in nlu.food_words(t)):
            return None
        resize(draft, rows[ask["line"]], amount.of(rows[ask["line"]].quantity))
        return await finish(talk, order, draft)
    offered = [rows[n] for n in ask["lines"]]
    words = nlu.food_words(t)
    hit = [i for i in offered if t == remarks_chat.label(i).lower()] or [i for i in offered if words and all(w in i.name.lower() for w in words)]
    exact = [i for i in hit if rules.base(i.name) == " ".join(words)]
    hit = by_note(exact or hit or ([] if words else offered), t)
    if len(hit) != 1 and (n := next((n for w, n in rules.ORDINALS.items() if re.search(rf"\b{w}\b", t)), None)) is not None:
        hit = offered[n : n + 1]
    if len(hit) != 1:
        return None
    return await alter(talk, order, draft, ask["text"], int(hit[0].line)) or await finish(talk, order, draft)


async def finish(talk, order, draft):
    """Show the new version for a yes. An order without dishes is a cancellation."""
    if not draft.items and not any(i.who for i in order.items):
        reply = await talk.cancel(lambda o: o.order_id == order.order_id)
        reply.text = "That would leave nothing in the order, so it means cancelling it. " + reply.text
        return reply
    return await review(talk, order, draft)


async def dish(talk, order, plan, t):
    """A dish from the restaurant of this order, checked again by the server at the review."""
    place = order.items[0]
    if not plan.query and not plan.cuisine:
        return Reply(text=f"Which dish from {place.restaurant} should I add? Only that restaurant can add to this order.", suggest=[f"Show the menu of {place.restaurant}"])
    r = await talk.call("search_restaurants", query=plan.query, cuisine=plan.cuisine, restaurant_id=place.restaurant_id, sort="price", limit=100)
    found = [] if r.note else rules.exact(plan.query, r.items) or r.items
    if not found:
        return Reply(text=f"{place.restaurant} has no {plan.query or plan.cuisine} that suits you right now. A dish from another restaurant needs its own order. This order is unchanged.", suggest=[f"Show the menu of {place.restaurant}"])
    return found[0]


# Review and decision


async def review(talk, order, draft):
    page = amendments.review(talk.account.uid, order.order_id, order.revision, draft)
    talk.trace("review_change", "review_change → " + (f"₹{page.total}" if page.ok else page.error))
    return say(page)


def money(n):
    return "No price change" if not n else f"{'+' if n > 0 else '−'}₹{abs(n):,}"


def say(page, lead=""):
    """A review in words. The page shows the same review as a card with two buttons."""
    if not page.confirmation_id:
        return Reply(text=page.error, result=page.order and Result(order=page.order), suggest=["Track my order"], change=page.model_dump() if page.order else None)
    order = page.order
    rows = "\n".join(page.lines)
    text = (
        f"{lead or 'Here is the change to your order from ' + order.items[0].restaurant + '. Nothing is saved yet.'}\n{rows}\n"
        f"₹{order.total:,} → ₹{page.total:,} · {money(page.difference)}. Arrives about {page.arrives_in} min after ordering."
        + "".join(" " + w for w in page.warnings)
    )
    if page.needs_extra_confirmation and page.ok:
        text += f" ₹{page.total:,} is {' and '.join(page.extra_confirmation_reasons)}, so I'll ask you twice."
    text += f" Say yes before {until(order)} to save it. Your original order continues unless you confirm."
    return Reply(
        text=text, lead=lead or "Check the change. Your original order continues unless you confirm it.",
        result=Result(order=order, confirmation_id=page.confirmation_id, expires_at=page.expires_at, total=page.total),
        change=page.model_dump(), kind="change",
    )  # fmt: skip


async def decide(talk):
    """The next message after a review. Only a clear yes saves it."""
    turn = talk.turn
    ticket, said = turn.confirmation_id, nlu.intent(turn.text)
    t = nlu.clean(turn.text).strip(" .!?")
    if said == "yes" or re.match(r"(?:yes,? )?(?:confirm|save|apply) (?:the |these |those |my )?changes?$", t):
        page = amendments.confirm(talk.account.uid, "", ticket)
        talk.trace("confirm_change", "confirm_change → " + ("saved" if page.applied else page.error))
        if page.applied:
            o = page.order
            return Reply(text=f"Saved. Your order from {o.items[0].restaurant} is now {answers.bits(o)}, total ₹{o.total:,}. It's the same order, and you can still change it until {until(o)}. Payment is simulated.", result=Result(order=o), change=page.model_dump(), suggest=["Track my order"])
        return say(page, page.error)
    held = amendments.opened(talk.account.uid, ticket)
    if said == "soft" and held:
        reply = await review(talk, held[0], held[1])
        reply.text = "I need a clear yes before I change the order.\n" + reply.text
        return reply
    turn.confirmation_id = ""
    if said == "no" or re.search(r"\b(?:discard|forget|undo|cancel) (?:it|that|this|(?:the |these |my )?changes?)\b", t):
        amendments.discard(talk.account.uid)
        return Reply(text="Okay, I've discarded that change. Your original order continues.", suggest=["Track my order"])
    if held and not nlu.question(turn.text) and not said and (remarks_chat.read(turn.text)[0] or not nlu.NEGATED.search(t)):
        order, draft = held
        marks, rest = remarks_chat.read(turn.text)
        if m := remarks_chat.DROP.search(t):
            return await unnote(talk, order, draft, m)
        if marks or changes(t):
            return await propose(talk, order, draft, pick([order], t, NAMED.search(t))[1], marks, rest)
    amendments.discard(talk.account.uid)
    return None
