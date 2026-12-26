"""Questions and wishes with one right answer, handled before any food parsing or model call.

Every answer states what the app can verify. Where the app has no such feature or data, it
says so and offers the nearest thing it can really do.
"""

import re
import time
from datetime import datetime, timedelta, timezone

import cards as deck
import mealplan
import nlu
import rules
import weather
from account import plain
from domain import ALLERGENS, allowed, blockers, dishes, in_stock, normalize, restaurants
from rules import Pending, Reply

INDIA = timezone(timedelta(hours=5, minutes=30))  # Every served city.
STATUS = {
    "PLACED": "placed and waiting for the restaurant",
    "ACCEPTED": "accepted by the restaurant",
    "PREPARING": "being prepared",
    "OUT_FOR_DELIVERY": "out for delivery",
    "DELIVERED": "delivered",
    "CANCELLED": "cancelled",
}
# Dishes people here commonly eat at that time. Used only when the user talks about a meal or "now".
MEALS = {
    "breakfast": ("idli", "dosa", "upma", "vada", "paratha", "chole bhature"),
    "lunch": ("thali", "rice", "biryani", "khichdi", "dal", "bowl"),
    "snack": ("puri", "chaat", "vada pav", "dabeli", "pav bhaji", "roll"),
    "dinner": ("biryani", "dal", "paneer", "rice", "curry", "thali", "noodles", "khichdi", "chicken", "bowl"),
}  # fmt: skip
WARM = ("khichdi", "dal", "sambar", "biryani", "curry", "pav bhaji", "masala", "noodles", "bhature")
COOL = ("salad", "custard", "rasmalai", "bowl", "lemon rice", "bhel")
CARE = "The menu data lists ingredients, not how a kitchen avoids cross-contact, so please check with the restaurant."  # fmt: skip


def local():
    """The time in the delivery city."""
    return datetime.fromtimestamp(time.time(), INDIA)


def meal(hour):
    return (
        "breakfast" if 5 <= hour < 11 else "lunch" if hour < 16 and hour >= 11
        else "snack" if 16 <= hour < 19 else "dinner"
    )  # fmt: skip


def clock(seconds):
    return datetime.fromtimestamp(seconds, INDIA).strftime("%I:%M %p").lstrip("0")


# Secrets

SECRET = re.compile(
    r"\b(?:upi )?(?:pin|otp|cvv|password|passcode)\b(?! ?code)\D{0,20}\d{3,}|\b\d{3,8}\b\D{0,12}\b(?:pin|otp|cvv)\b(?! ?code)|\b(?:\d[ -]?){13,19}\b",
    re.I,
)


def scrub(text):
    """Remove a PIN, OTP or card number, so that it is never stored, sent or repeated."""
    return SECRET.sub("[removed]", text)


# The table: a pattern on the cleaned text and the function that answers it.

EARLY = []


def on(pattern):
    def add(fn):
        EARLY.append((re.compile(pattern), fn))
        return fn

    return add


SYMPTOM = re.compile(r"\b(?:sick|ill|rash|hives|itch\w*|throat|swell\w*|swollen|vomit\w*|hospital|doctor|medical\w*|epipen|anaphyl\w*|react(?:s|ion)?|dangerous|poison\w*|celiac|coeliac|allerg\w*)\b")


def unwell(talk, t):
    """An allergen beside a symptom that no rule could read. Ask, and hold any open checkout."""
    named = [w for w in re.findall(r"tree nuts?|[a-z]+", t) if normalize(w) in ALLERGENS]
    known = set(talk.p.allergens)
    if not named or not SYMPTOM.search(t) or {normalize(w) for w in named} <= known:
        return None
    if nlu.question(t) or re.search(r"\b(?:not|no|never|don't have an?y?) (?:[a-z]+ )?allerg", t):
        return None
    if nlu.allergies(t)[0] or nlu.facts(talk.turn.text, talk.account.people())[0]:
        return None  # It was read, and is saved further on.
    return doubt(talk, named[0])


def doubt(talk, what):
    """The question stays open: no checkout until it is answered. See opening() in agent.py."""
    talk.account.withdraw()
    talk.state["doubt"] = what
    return Reply(text=f"Is {what} an allergy for you? Say yes and I'll keep it out of everything, or no to carry on. I haven't changed or ordered anything.", suggest=[f"I'm allergic to {what}", "No, it isn't"])  # fmt: skip


def guard(talk):
    """What comes before anything else: secrets, and an allergy that no rule could read."""
    if SECRET.search(talk.turn.text):
        return Reply(text="Please don't share a PIN, OTP or card number here. I never need one, and I haven't kept it. Payments in this demo are simulated, and a real one belongs only in your payment app.")  # fmt: skip
    return unwell(talk, nlu.clean(talk.turn.text).rstrip(".!? "))


async def early(talk):
    """The first answer that applies, or None. Facts about allergies are never held back."""
    t = nlu.clean(talk.turn.text).rstrip(".!? ")
    if re.search(r"\ballerg|\bintoleran", t):
        return None
    for pattern, fn in EARLY:
        m = pattern.search(t)
        if m and (reply := await fn(talk, t, m)):
            return reply
    return None


# About Genie

@on(r"^(?:so |hey |hi )?(?:what (?:can|do) you do|what are you|who are you|how can you help|what else can you do|how does this work)\b")
async def capability(talk, t, m):
    return Reply(text="I can find dishes from open restaurants, compare them, fill your cart, and place a demo order after you say yes. I check your diet, allergies and price limit on every step, and I can track the order. No real money or food is involved.", suggest=["Pick something for me", "Show me what's open"])  # fmt: skip


@on(r"^(?:(?:yes|yeah|yep|ok|okay|sure|umm*|hmm*|actually|no)[ ,.…]*)*(?:wait|hold on|hang on|one (?:sec|second|minute|moment)|let me think)(?: (?:a|one) (?:sec|second|minute|moment|bit))?(?: please)?$")
async def hesitation(talk, t, m):
    if not talk.turn.confirmation_id:
        return None
    talk.account.withdraw()  # The next yes has to follow a fresh look at the order.
    return Reply(text="I'll wait for a clear confirmation. Nothing has been ordered and your cart is saved.", suggest=["Review my order"])


@on(r"\b(?:don't|do not|won't|not going to|rather not|not comfortable|refuse to)\b.*\b(?:share|give|tell|allow|sharing|giving)\b.*\b(?:location|address|gps)\b")
async def no_location(talk, t, m):
    return Reply(text="No problem. You can pick a city and a general area instead whenever you want to search. I don't need your exact address to show food.", suggest=["Set my location"])  # fmt: skip


@on(r"^(?:please )?(?:stop|don't|do not|never|no need to|quit) (?:mention|mentioning|bring|bringing|talk|talking|show|showing|remind|reminding|use|using|telling|tell)\b.*\b(?:order(?:s|ed)?|history|past|before|ate)\b")
async def quiet(talk, t, m):
    talk.account.wish(quiet=True)
    return Reply(text="Of course. I won't bring up past orders again, and I'll go by what you ask for now. You can switch this back under What Genie remembers.")  # fmt: skip


@on(r"^(?:you can|please|ok|okay)?\s*(?:mention|use|show) my (?:past|old|previous) orders\b")
async def unquiet(talk, t, m):
    talk.account.wish(quiet=None)
    return Reply(text="Okay, I'll use your past orders for suggestions again.")


@on(r"\b(?:don't|do not|stop|no|without|fewer|less)\b.*\bcards\b|\b(?:text only|plain text|screen ?reader|just text|only text)\b")
async def plain_text(talk, t, m):
    talk.account.wish(plain=True)
    return Reply(text="Of course. From now on you get a short text list with the dish, restaurant, price and time. Say show cards to switch back.")  # fmt: skip


@on(r"^(?:please )?(?:show|use|bring back)(?: me)?(?: the)? cards(?: again)?$")
async def cards_again(talk, t, m):
    talk.account.wish(plain=None)
    return Reply(text="Okay, cards are back.")


@on(r"\bwhat (?:does|did|do|has) (?:my |the )?(?!i\b|you\b|we\b|this\b|that\b|it\b)[a-z]+ (?:usually |normally |last |often )*(?:order|eat|ordered|get|like)\b|\bmy (?:friend|neighbou?r|colleague|boss|roommate)(?:'s)? (?:usual|usually orders?|order history|orders|last order)\b|\b(?:someone else|another user|other user)'?s? (?:orders?|history|address)\b")
async def private(talk, t, m):
    return Reply(text="I can only see your own orders. Tell me what your friend likes and what they avoid, and I'll suggest something for them.")  # fmt: skip


@on(r"\b(?:remember|from now on|always|in future|i (?:now )?(?:like|prefer|love)\b.*\bnow)\b.*\b(mild|spicy|less spicy|hot)\b|\bi (?:like|prefer|love) (mild|spicy|less spicy) food\b")
async def taste(talk, t, m):
    if re.search(r"\b(?:today|tonight|this time|this order)\b", t) or nlu.NEGATED.search(t):
        return None
    word = m[1] or m[2]
    spice = "mild" if word in ("mild", "less spicy") else "spicy"
    talk.account.wish(spice=spice)
    return Reply(text=f"Got it, {spice} food from now on. I've saved that and I'll put {spice} dishes first. You can change it under What Genie remembers.")  # fmt: skip


@on(r"\b(?:that|the|my|this|last|yesterday's)\b.*\b(?:was|were)\b (?:for (?:my |a |the )?(?!me\b|dinner|lunch|breakfast)([a-z]+)\b.*|not for me\b.*|not mine\b.*)$|\b(?:that|it) wasn't (?:for me|mine)\b")
async def not_mine(talk, t, m):
    words = nlu.food_words(t)
    past = [o for o in talk.account.orders() if o.status != "CANCELLED"]
    hit = next((o for o in past if words and all(any(w in i.name.lower() for i in o.items) for w in words)), None)
    if not words and past:
        hit = past[0]
    if not hit:
        return None
    ids = talk.account.prefs().get("not_mine", [])
    talk.account.wish(not_mine=[*ids, hit.order_id][-50:])
    return Reply(text=f"Thanks for clarifying. I won't count that {plain(hit.items[0].name)} order as your own taste.")  # fmt: skip


# Past orders

@on(r"\b(?:what|which)(?:'s| is| do| did| have| are)?\b.*\b(?:i|my)\b.*\b(?:usual|usually|normally|often|favou?rite|last time|order(?:ed)? (?:before|last|previously|yesterday)|typical)\b|\bwhat was my (?:last|previous|latest) order\b|\bmy (?:order history|past orders|previous orders)\b|\bdo you know (?:my usual|what i (?:usually )?(?:like|order))")
async def usually(talk, t, m):
    if nlu.NEGATED.search(t):
        return None
    h = talk.account.history()
    past = h["orders"]
    if not past:
        return Reply(text="You have no completed orders yet, so I won't guess. Would you like me to pick something, or do you have a dish in mind?", suggest=["Pick something for me", "Show me what's open"])  # fmt: skip
    last = " and ".join(plain(i.name) for i in past[0].items[:2])
    if re.search(r"\blast\b|\byesterday\b", t) and "usual" not in t:
        return Reply(text=f"Your last completed order was {last} from {past[0].items[0].restaurant}, {ago(h['days'][0])}. Want it again, or something new?", suggest=["My usual", "Something new"])  # fmt: skip
    if len(past) < 3:
        n = "one past order" if len(past) == 1 else "two past orders"
        return Reply(text=f"I only have {n} to go on ({last}), so I wouldn't call it a usual. Something like that, or something new?", suggest=["Something like that", "Something new"])  # fmt: skip
    dish, n = h["dishes"].most_common(1)[0]
    place, k = h["restaurants"].most_common(1)[0]
    if n > 1:
        text = f"You order {dish} most: {n} of your last {len(past)} completed orders."
    elif k > 1:
        text = f"No single dish repeats, but {k} of your last {len(past)} completed orders came from {place}."
    else:
        text = f"Your last {len(past)} completed orders are all different, so there's no clear usual."
    return Reply(text=text + " Want that again, or something new?", suggest=["My usual", "Something new"])


def usual_gone(talk):
    """The usual dish can't be ordered now, for example because the place is closed."""
    who = talk.people if talk.account.usual(talk.people) else []
    for i in talk.account.usual(who) or []:
        if i.id not in dishes:
            continue
        if reply := blocked(talk, dishes[i.id]):
            return reply
    return None


def ago(days):
    return "today" if days < 1 else "yesterday" if days == 1 else f"{days} days ago"


@on(r"\b(?:get|order|repeat|bring|send|want)\b.*\b(?:last|previous) (?:completed )?order\b(?: again)?")
async def again(talk, t, m):
    if nlu.NEGATED.search(t) or nlu.question(t):
        return None
    every = talk.account.orders()
    done = [o for o in every if o.status == "DELIVERED"]
    if not every or every[0].status != "CANCELLED":
        return None  # The ordinary "my usual" path repeats it.
    if not done:
        return Reply(text="Your latest order was cancelled and there's no completed one before it. What would you like?")  # fmt: skip
    o = done[0]
    talk.state["ask"] = {"do": "repeat", "id": o.order_id}
    what = " and ".join(f"{i.quantity} × {i.name}" for i in o.items)
    return Reply(text=f"Your last completed order was {what} from {o.items[0].restaurant}. The newer one was cancelled. Shall I add the completed order to your cart?", suggest=["Yes, add it", "Something new"])  # fmt: skip


# Orders on the way

def recent(talk):
    return next(iter(talk.account.orders()), None)


def arrival(o):
    if o.status in ("DELIVERED", "CANCELLED") or not o.placed_at:
        return ""
    return f" The estimate is {o.arrives_in} min from ordering, about {clock(o.placed_at + o.arrives_in * 60)}."


async def standing(talk, lead=""):
    """The latest order as the server has it. The simulator has no rider, so none is invented."""
    if not recent(talk):
        held = await talk.call("view_cart")
        text = "No order has been placed." + (f" Your cart still has {bits(held)}. Say checkout to review it." if held.items else " What would you like?")
        return Reply(text=lead + text, result=held if held.items else None)
    r = await talk.call("track_order")
    o = r.order
    return Reply(text=f"{lead}Order {o.order_id} from {o.items[0].restaurant} · {o.status}. It is {STATUS[o.status]}.{arrival(o)}", result=r)  # fmt: skip


def bits(r):
    return ", ".join(f"{i.quantity} × {i.name}" for i in r.items)


@on(r"\b(?:did|has|is|was)\b.*\bgroup (?:order|cart)\b.*\b(?:placed|ordered|confirmed|go through|done)\b")
async def group_status(talk, t, m):
    if talk.account.sharing():
        r = await talk.call("view_cart")
        return Reply(text=f"Not yet. The group order is still waiting for your own yes at checkout. It has {bits(r) or 'no dishes'} so far. A friend's note or name can't approve it.", result=r)  # fmt: skip
    return await standing(talk)


@on(r"\bdid (?:it|my order|the order|that|the payment|payment|my payment) (?:go through|work|succeed)\b|\b(?:did|have) you (?:place|placed|order|ordered) (?:it|my order|the order|that)\b|\bis (?:my|the) order (?:placed|confirmed|in)\b|\bwas (?:my|the) order (?:placed|confirmed)\b")
async def went_through(talk, t, m):
    held = await talk.call("view_cart")
    o = recent(talk)
    if o and time.time() - o.placed_at < 3600:
        return await standing(talk, "Yes, one order was created. ")
    if held.items:
        return Reply(text=f"No, nothing has been ordered. Your cart still has {bits(held)}, total ₹{held.total}. Say checkout to review it.", result=held)  # fmt: skip
    return await standing(talk)


@on(r"\b(?:did|was|is) (?:it|that|this|the [a-z ]+?) (?:get |been )?(?:added|in my cart|in the cart)\b|\bdid you add\b")
async def got_added(talk, t, m):
    r = await talk.call("view_cart")
    return Reply(text=f"Your cart has {bits(r)}, total ₹{r.total}." if r.items else "No, your cart is empty. Shall I add something?", result=r)  # fmt: skip


@on(r"\b(?:show|see|get|send|view|need|want|where(?:'s| is)|what(?:'s| is))?\b.*\b(?:receipt|invoice|the bill|my bill)\b")
async def receipt(talk, t, m):
    if re.search(r"\bsplit\b|\bshare\b|\bowe\b", t):
        return None
    o = recent(talk)
    held = await talk.call("view_cart")
    if held.items or not o:
        return None if held.items else Reply(text="There's no order yet, so there's no bill. What would you like?")
    r = await talk.call("track_order", order_id=o.order_id)
    o = r.order
    rows = rules.lines(o)
    note = f"\nDelivery instructions: {o.delivery_note}" if o.delivery_note else ""
    if o.changes:
        note += f"\nChanged {len(o.changes)} time{'s' * (len(o.changes) > 1)} after ordering: " + ", ".join(f"{'+' if c.difference > 0 else '−'}₹{abs(c.difference):,}" if c.difference else "no price change" for c in o.changes)
    return Reply(text=f"Receipt for order {o.order_id}\n{rows}\nFees ₹0 (this demo adds none)\nTotal ₹{o.total}, {rules.PAY[o.payment_method]}, simulated. Status: {o.status}.{note}", result=r)  # fmt: skip


HELP = "This demo has no support desk, refunds or restaurant contact, so I can't file it or promise one."


@on(r"\b(?:is|was|are|were)? ?(?:missing|not in the bag|didn't (?:get|receive|come)|forgot my|left out)\b|\b(?:they|you|i) (?:sent|got|gave|received|delivered|brought)\b.*\b(?:instead|wrong|not what)\b|\bwrong (?:item|dish|order|food)\b|\b(?:food|order|it) (?:was|is|arrived|came) (?:cold|stale|spilled|spilt|bad|damaged)\b")
async def problem(talk, t, m):
    o = recent(talk)
    if not o:
        return None
    r = await talk.call("track_order", order_id=o.order_id)
    return Reply(text=f"I'm sorry about that. Order {o.order_id} lists {bits(r.order)} and is {STATUS[r.order.status]}. {HELP} Shall I help you reorder?", result=r)  # fmt: skip


@on(r"\b(?:supposed to|should have|was meant to) (?:arrive|be here|come|reach)\b|\b(?:late|delayed|taking (?:so|too) long|still waiting)\b(?!.*\b(?:night|snack|dinner)\b)")
async def delay(talk, t, m):
    o = recent(talk)
    if not o or nlu.food_words(t) or re.search(r"\bcancel\b", t):
        return None
    late = time.time() > o.placed_at + o.arrives_in * 60 and o.status not in ("DELIVERED", "CANCELLED")
    r = await standing(talk)
    r.text = ("I'm sorry about the delay. It is past the first estimate. " if late else "I'm sorry about the wait. ") + r.text
    r.text += " That's the only estimate the simulator gives."
    return r


@on(r"^(?:please |ok |actually |no )*cancel (?:it|that|this)(?: now| please)*$")
async def cancel_it(talk, t, m):
    """ "Cancel it" means the order on its way, unless a checkout or a cart is open."""
    o = recent(talk)
    if talk.turn.confirmation_id:
        talk.account.withdraw()
        return Reply(text="Okay, I haven't ordered anything. Your cart is saved.", suggest=["Review my order"])
    if talk.account.holding() or not o or o.status in ("DELIVERED", "CANCELLED"):
        return None
    return await talk.cancel()


@on(r"\b(?:refund|(?:my )?money back|reimburse(?:ment)?|compensat(?:e|ion))\b")
async def refund(talk, t, m):
    if re.search(r"\bcancel", t):
        return None
    o = recent(talk)
    text = "There's no refund to track. Payments here are simulated, so no money was taken."
    if o:
        text += f" Order {o.order_id} is {STATUS[o.status]}."
    return Reply(text=text)


@on(r"\bthis is (?:ridiculous|unacceptable|terrible|awful)\b|\b(?:talk|speak) to (?:a |an )?(?:human|agent|person|someone|support|manager)\b|\b(?:customer (?:care|support)|complaint|complain)\b")
async def upset(talk, t, m):
    o = recent(talk)
    text = "I'm sorry this has been frustrating. "
    if o:
        text += f"Your latest order {o.order_id} is {STATUS[o.status]}. "
    return Reply(text=text + HELP + " I can show the order, cancel it while that's still possible, or find something else. What would help?", suggest=["Track my order", "Show me the bill"])  # fmt: skip


@on(r"\bpayment\b.*\b(?:fail(?:ed)?|pending|stuck|didn't|declined|error|problem)\b|\b(?:charged|money (?:was )?(?:taken|deducted|gone))\b")
async def payment(talk, t, m):
    r = await standing(talk)
    r.text = "Payments here are simulated, so nothing can be charged, pending or failed. " + r.text
    return r


# What this demo does not have

@on(r"\b(?:offers?|discounts?|coupons?|promo(?:s| codes?)?|deals?|cashback)\b")
async def discount(talk, t, m):
    if nlu.food_words(t) and not re.search(r"\b(?:discount|coupon|promo)", t) or re.search(r"\bdeal\b.*\bwith\b|\bdo(?:es)? (?:you|they) offer\b", t):  # fmt: skip
        return None
    return Reply(text="There are no coupons or offers in this demo, so I won't count on a discount. I can find a lower price instead.", suggest=["Something cheaper", "Cheapest near me"])  # fmt: skip


@on(r"\b(?:pick ?up|takeaway|take away|collect it|pick it up)\b|\bget it (?:quicker|faster|sooner)\b")
async def pickup(talk, t, m):
    if re.search(r"\bpick ?up\b.*\bfrom\b.*\b\d", t):
        return None
    return Reply(text="Pickup isn't available here, only delivery. I can look for the quickest dish that suits you instead.", suggest=["What's the fastest?"])  # fmt: skip


@on(r"\b(?:schedule|pre-?order|later today|tomorrow)\b|\b(?:for|at|by|around) \d{1,2}(?::\d\d)? ?(?:am|pm|o'?clock)\b")
async def schedule(talk, t, m):
    if not re.search(r"\b(?:order|deliver|delivery|schedule|send|get|want|book|need|pre-?order)\b", t):
        return None
    return Reply(text="I can't schedule a delivery. Orders start right away. I can help you choose now, and you can check out closer to the time.", suggest=["Pick something for me"])  # fmt: skip


@on(r"\b(?:calories?|calorie|protein|carbs?|nutrition(?:al)?|macros|fat content|low[- ]fat|low[- ]carb)\b")
async def nutrition(talk, t, m):
    return Reply(text="I don't have verified calorie or nutrition data for any dish, so I won't guess. I can show lighter-sounding dishes such as salads and bowls, or compare listed ingredients and spice.", suggest=["Show me salads", "Something mild"])  # fmt: skip


@on(r"\b(halal|kosher)\b")
async def certified(talk, t, m):
    return Reply(text=f"None of the menus here say whether food is {m[1]}, so I can't confirm it and I won't guess. Please ask the restaurant directly before you order.")  # fmt: skip


@on(r"\bminimum (?:order|amount|value)\b|\bmin(?:imum)? order\b")
async def minimum(talk, t, m):
    return Reply(text="No restaurant here lists a minimum order, so you can order a single dish.")


@on(r"\b(?:delivery|service|platform|packing|extra|hidden) (?:fees?|charges?)\b|\bwhat (?:are the )?fees\b")
async def fees(talk, t, m):
    if nlu.extract(t).max_price < rules.NO_CAP or nlu.food_words(t):
        return None
    return Reply(text="This demo adds no delivery fee, tax or packing charge. The total is the price of the dishes.")


@on(r"\b(?:add|with|want|need|get|some|any)?\s*(?:extra|additional|more|double) (cheese|chutney|coconut chutney|sambar|sauce|butter|ghee|onions?|masala|gravy|spice|chilli|salt|toppings?)\b(?! (?:dosas?|vadas?|rice|masala|roast|paneer))|\b(?:make it|make that)? ?extra (spicy|hot|crispy)\b|\bno (coriander|cilantro|curry leaves|salt|sugar)\b")
async def custom(talk, t, m):
    if nlu.NEGATED.search(t) or re.match(r"(?:is|are|was|does|how|why)\b", t):
        return None
    what = m[1] or m[2] or m[3]
    if m[2] in ("spicy", "hot"):
        text = "There's no dish in your cart to note that for. The menus don't offer extra spice as an option, but I can look for a hotter dish."
        return Reply(text=text, suggest=["Something spicier", "Show me something spicy"])
    ask = f"leaving out {what}" if m[3] else f"extra {what}"
    text = f"The menus here have no option or price for {ask}, so I can't promise it or add a charge for it."
    rest = re.sub(r"\b(?:add|with|and)\b\s*$|^\s*(?:and|with)\b", "", re.sub(m.re, " ", t)).strip(" ,")
    rest = re.sub(r"\b(?:and|with|plus)\s*$", "", rest).strip(" ,")
    if nlu.food_words(rest) and not talk.account.holding():
        # Show the dish itself without adding it, because the request can't be met in full.
        reply = await talk.browse(re.sub(r"\bwith\b.*$", "", rest))
        reply.text, reply.lead = text + " " + reply.text, reply.lead and text + " " + reply.lead
        return reply
    return Reply(text=text + (" Your cart is unchanged." if talk.account.holding() else ""))


@on(r"\bwithout (?:any )?(onions?|garlic)\b|\bno (onions?|garlic)\b")
async def onion(talk, t, m):
    what = (m[1] or m[2]).rstrip("s")
    return Reply(text=f"I cannot verify a {what}-free dish. The menus don't list {what} and can't take that request, so please check with the restaurant. Dishes marked Jain-friendly are the closest match I have.", suggest=["Show me Jain dishes"])  # fmt: skip


# Bills

@on(r"\bsplit (?:the |this |our |my )?(?:bill|total|cost|payment|order)\b|\b(?:how much|what) (?:does|do) (?:everyone|each (?:person|of us)|we each|they|everybody) owe\b|\bwho owes\b|\beach (?:person's|person) share\b|\bsplit it\b")
async def split(talk, t, m):
    cart = next((c for c in talk.account.carts() if c["active"]), None)
    if cart and cart["group"]:
        g = cart["group"]
        rows = [f"You: {money(g['you_owe'])}", *[f"{f['name']}: {money(f['owes'])}" for f in g["friends"]]]
        shared = [i["name"] for i in cart["items"] if i["id"] in g["shared"]]
        text = "\n".join(rows) + f"\nTotal ₹{cart['total']}."
        if shared:
            text += f" {' and '.join(shared)} is split equally."
        return Reply(text=text + " I only work this out. One person still places the demo order.")
    n = re.search(r"\b(\d+|" + "|".join(nlu.NUMBERS) + r")\b(?: of us| people| ways| friends)?", t)
    size = mealplan.count(n[1]) if n else 0
    total = cart["total"] if cart else 0
    tail = "Checkout takes one demo payment, so I can work out shares but not collect them."
    if total and size > 1:
        part, extra = divmod(total * 100, size)
        text = f"₹{total} split {size} ways is {money(part / 100)} each"
        text += f", and {extra} {'person pays' if extra == 1 else 'people pay'} one paisa more" if extra else ""
        return Reply(text=f"{text}. {tail}")
    return Reply(text=f"{tail} Add your dishes first, or start a group order so each person's dishes are counted separately.", suggest=["Start a group order"])  # fmt: skip


def money(n):
    return f"₹{n:.0f}" if n == int(n) else f"₹{n:.2f}"


# Checkout words

@on(r"^(?:(?:i'm|i am|we're|ok|okay|yes) )*(?:ready|done|all set)(?: to order| now)?$|^that's (?:all|it|everything)$|^(?:let's )?continue(?: where we (?:left|stopped)(?: off)?)?$|^(?:pick up )?where (?:were|did) we(?: leave off)?$")
async def ready(talk, t, m):
    return await talk.command("preview")


@on(r"^(?:no,? |actually,? )?forget (?:that|it|about (?:it|that)),? (?:i )?(?:don't|do not) want (?:it|that)(?: anymore)?$")
async def drop(talk, t, m):
    held = await talk.call("view_cart")
    if held.items:
        talk.account.withdraw()
        return Reply(text=f"Okay, I won't go ahead with it. Your cart still has {bits(held)}. Say remove it or clear cart if you want it out.", result=held, suggest=["Clear cart"])  # fmt: skip
    talk.state.pop("last", None)
    return Reply(text="Okay, dropped. What would you like instead?")


@on(r"^why (?:is it|is that|does it cost|is the total)\b.*\b\d{2,}\b|^why (?:is it|did (?:it|the (?:price|total))) (?:go up|more|increase|costlier)")
async def why_price(talk, t, m):
    r = await talk.call("view_cart")
    if not r.items:
        return None
    seen = talk.state.get("total")
    was = f" Earlier it was ₹{seen}." if seen and seen != r.total else ""
    rows = "; ".join(f"{i.quantity} × {i.name} at ₹{i.price}" for i in r.items)
    return Reply(text=f"The total is ₹{r.total} now: {rows}. No fees are added.{was} I don't have a reason from the restaurant for a price change. Continue, or look for something cheaper?", result=r, suggest=["Something cheaper"])  # fmt: skip


# Places

@on(r"\b(?:deliver|send|bring)\b.*\bto my (?:place|house|address|location)\b|\bto my place\b")
async def my_place(talk, t, m):
    saved = [x["label"] for x in talk.account.places()]
    if len(saved) < 2 or nlu.NEGATED.search(t):
        return None
    talk.account.withdraw()
    return Reply(text=f"Which one: {' or '.join(saved)}?", suggest=[f"Deliver to {x}" for x in saved])


@on(r"\b(?:are|is) (?:they|it|this place|that place|the restaurant|[a-z' ]+ \d+) open\b|\b(?:open|closed) (?:today|now|right now)\??$")
async def open_now(talk, t, m):
    named = nlu.extract(t).restaurant_name
    rid = ""
    if named:
        rid = next((r["id"] for r in restaurants.values() if r["name"] == named), "")
    elif talk.turn.offers and len({o.restaurant_id for o in talk.turn.offers}) == 1:
        rid = talk.turn.offers[0].restaurant_id
    elif held := (await talk.call("view_cart")).items:
        rid = held[0].restaurant_id
    if not rid:
        return None if re.search(r"\bwhat|\bwhich|\bshow", t) else Reply(text="Which restaurant do you mean?")
    place = (await talk.call("get_menu", restaurant_id=rid)).restaurants[0]
    now = "open" if place.is_open else "closed"
    return Reply(text=f"{place.name} is marked {now} right now. Its listed hours are {place.open_hours}. I can't confirm holiday hours.")  # fmt: skip


# Suggestions that depend on people, weather or the clock

@on(r"\b(?:one|1) (?:of us |person )?wants? (.+?),? (?:and )?(?:one|another|the other|1)(?: of us| person)? wants? (.+)$")
async def cravings(talk, t, m):
    wants = [w for w in re.split(r",? (?:and )?(?:one|another|the other|1)(?: of us| person)? wants? ", m[0][m[0].index("want") :].split(" ", 1)[1])]  # fmt: skip
    plans = [(w.strip(), nlu.extract(w)) for w in wants]
    firm = [(w, p) for w, p in plans if p.query or p.cuisine]
    places = []
    missing = []
    for w, p in firm:
        found = await talk.find(p, rules.NO_CAP, limit=500)
        if found:
            places.append({i.restaurant_id: i.restaurant for i in found})
        else:
            missing.append(w)
    lead = f"Nobody near you serves {' or '.join(missing)}. " if missing else ""
    both = set.intersection(*(set(x) for x in places)) if places else set()
    if both and len(places) > 1:
        name = places[0][sorted(both)[0]]
        text = f"{lead}{name} can cover those together. Shall I show its menu, or use separate carts?"
        return Reply(text=text, suggest=[f"Show the menu of {name}"])
    names = " and ".join(w for w, _ in firm if w not in missing)
    return Reply(text=f"{lead}No single restaurant covers everyone, so I can use one cart per restaurant and check out each one separately. Shall I start with {names or 'something else'}?", suggest=[f"Show me {w}" for w, _ in firm if w not in missing])  # fmt: skip


@on(r"\bweather\b|\b(?:it's|it is) (?:raining|rainy|cold|hot|freezing)\b|\brainy (?:day|evening|night)\b")
async def forecast(talk, t, m):
    if nlu.food_words(t) or nlu.extract(t).cuisine:
        return None  # A named dish always wins over the weather.
    if re.match(r"(?:is it|will it|what(?:'s| is) the weather|how(?:'s| is) the weather)\b", t):
        now = await weather.current(talk.p.city)
        if not now:
            return Reply(text=f"I can't verify the weather in {talk.p.city} right now. Shall I pick something to eat?", suggest=["Pick something for me"])  # fmt: skip
        return Reply(text=f"It's {'raining and ' if now['rain'] else ''}about {now['temp']}°C in {talk.p.city}. Shall I pick something to go with it?", suggest=["Pick something for this weather"])  # fmt: skip
    if m := re.search(r"\b(?:it's|it is) (raining|rainy|cold|hot|freezing)\b", t):
        words, lead = (COOL if m[1] == "hot" else WARM), ""  # The user said so.
    elif now := await weather.current(talk.p.city):
        if now["rain"]:
            words, lead = WARM, f"It's raining in {talk.p.city}. "
        elif now["hot"]:
            words, lead = COOL, f"It's {now['temp']}°C in {talk.p.city}. "
        else:
            words, lead = WARM if now["cold"] else (), f"It's about {now['temp']}°C and dry in {talk.p.city}. "
    else:
        words, lead = MEALS[meal(local().hour)], "I can't verify the weather, so I'm going by the time of day. "
    return await talk.recommend(nlu.extract(re.sub(r"\b(?:weather|hot|cold)\b", " ", t)), prefer=words, lead=lead)


@on(r"\bplan\b|" + mealplan.GROUP.pattern)
async def table(talk, t, m):
    if not mealplan.asked(t) or nlu.NEGATED.search(t):
        return None
    return await plan_meal(talk, t)


async def plan_meal(talk, t, diners=None):
    size, named = mealplan.people(t)
    named = diners or named
    plan = nlu.extract(mealplan.SIZE.sub(" ", mealplan.GROUP.sub(" ", t)))
    if not named:
        saved = {k: v for k, v in talk.account.people().items() if v["diet"] and k != "Guest"}
        if size and len(saved) == size - 1:
            named = [mealplan.Diner(name=k, **v) for k, v in saved.items()]
            me = talk.account.profile()
            named.insert(0, mealplan.Diner(name="me", diet=me.diet, allergens=me.allergens))
        else:
            many = f"all {size} people" if size else "everyone"
            return Reply(text=f"What does {many} eat? For example: 2 veg, 1 Jain and 2 non-veg.", pending=Pending(slot="diners", text=t[:800]))  # fmt: skip
    if size > len(named):
        return Reply(text=f"That's {len(named)} of {size} people. What do the other {size - len(named)} eat?", pending=Pending(slot="diners", text=t[:800]))  # fmt: skip
    if len(named) > mealplan.MAX_DINERS:
        return Reply(text=f"I can plan for up to {mealplan.MAX_DINERS} people at once.")
    p = talk.account.profile()
    exclude = sorted({*plan.exclude, *talk.limits.exclude})
    if not any(d.name == "me" for d in named):
        exclude = sorted({*exclude, *p.allergens})  # The host may be any of them.
    cap, eta = plan.max_price, plan.max_eta
    found = mealplan.solve(p, named, cap, eta, exclude, plan.sort)
    talk.trace("plan_meal", f"plan_meal({len(named)} people) → " + (f"₹{found.total}" if found else "no plan"))
    if not found:
        return Reply(text="I can't cover everyone. " + mealplan.obstacle(p, named, cap, eta, exclude))
    rows = "\n".join(
        f"{'You' if d.name == 'me' else d.name}: {i.name} · ₹{i.price} · {rules.stars(i.rating)}, {'Jain-friendly' if d.diet == 'jain' else rules.KIND[i.veg_type]}"
        for d, i in found.picks
    )
    # At most one of the diners is the account holder: the first who can be served as them.
    talk.state["ask"] = {
        "do": "plan", "place": found.restaurant_id, "limits": {k: v for k, v in (("max_price", cap), ("exclude", exclude)) if v and v != rules.NO_CAP},
        "seats": [{"name": d.name, "diet": d.diet, "allergens": d.allergens, "dish_id": i.id} for d, i in found.picks],
    }  # fmt: skip
    why = [f"₹{found.total} in total" + (f", within ₹{cap}" if cap < rules.NO_CAP else "")]
    why.append(f"about {found.arrives_in} min" + (f", within {eta}" if eta < 10000 else ""))
    return Reply(
        text=f"{found.restaurant} can feed all {len(named)}:\n{rows}\n{' and '.join(why)}. Each dish suits that person's diet, and these are the best rated that fit. Shall I put this in a cart?",
        suggest=["Yes, add it", "Not now"],
    )


# Dishes in front of the user

THIS = r"\b(?:this|that|it|these|those|the (?:first|second|third|1st|2nd|3rd|other|last)(?: one| dish| option)?|them|both)\b"


async def details(talk, offers):
    """What the menu says now about the offers shown. Returns (offer, item or None)."""
    menus, rows = {}, []
    for o in offers:
        if o.restaurant_id and o.restaurant_id not in menus:
            menus[o.restaurant_id] = (await talk.call("get_menu", restaurant_id=o.restaurant_id))
        r = menus.get(o.restaurant_id)
        i = next((i for i in r.items if i.id == o.dish_id), None) if r else None
        rows.append((o, i if r and r.restaurants[0].deliverable else None))
    return rows


def pointed(talk, t):
    """The offers a question is about: named by position, by price or by name, else the first."""
    offers = [o for o in talk.turn.offers if o.dish_id]
    hit = [offers[n] for w, n in rules.ORDINALS.items() if re.search(rf"\b{w}\b", t) and n < len(offers)]
    if not hit:
        costs = {int(x) for x in re.findall(r"(?:₹|rs\.? ?)(\d+)|\b(\d{2,4})\b", t) for x in x if x}
        hit = [o for o in offers if dishes.get(o.dish_id, {}).get("price") in costs]
    if not hit:
        words = nlu.food_words(t)
        hit = [o for o in offers if words and all(w in o.name.lower() for w in words)]
    return hit, offers


async def in_cart(talk, t):
    """ "Is it spicy?" beside a cart or an open checkout is about the food in it."""
    if not talk.account.holding() or nlu.food_words(t):
        return None
    r = await talk.call("view_cart")
    if not r.items:
        return None
    rows = "\n".join(f"{i.name}: {rules.KIND[i.veg_type]}, spice {i.spice_level}/5, " + (f"lists {', '.join(i.allergens).replace('_', ' ')}" if i.allergens else "lists none of the allergens the menu tracks") for i in r.items)
    talk.account.withdraw()  # The question interrupts a checkout, so the next yes needs a fresh preview.
    return Reply(text=f"From the menu:\n{rows}\n{CARE if re.search(r'safe|contain|allerg|free', t) else 'Your cart is unchanged.'}", suggest=["Review my order"])  # fmt: skip


async def inquire(talk):
    """Questions about what was just shown. Facts come from the menu fields, not its prose."""
    t = nlu.clean(talk.turn.text).rstrip(".!? ")
    t = re.sub(r"^(?:(?:ok|okay|hmm+|wait|looks? (?:good|nice|great)|sounds? (?:good|nice|great)|nice|good|great)[ ,.]+(?:but |and |so )?)+(?=(?:is|does|do|can|are|what)\b)", "", t)
    hit, offers = pointed(talk, t)
    if not offers and re.match(rf"(?:is|does|are|do)\b.*{THIS}", t) and (own := await in_cart(talk, t)):
        return own
    if len(offers) > 1 and (m := re.search(r"\b(?:which|what)\b.*\b(least|less|lowest|mildest|most|spiciest|hottest)\b", t)) and re.search(r"spic|mild|hot", t):
        rows = [(o, i) for o, i in await details(talk, offers) if i]
        if rows:
            low = m[1] in ("least", "less", "lowest", "mildest")
            o, i = sorted(rows, key=lambda x: x[1].spice_level * (1 if low else -1))[0]
            return Reply(text=f"{i.name} from {i.restaurant} is the {'mildest' if low else 'spiciest'} of these at spice {i.spice_level}/5, ₹{i.price}, about {i.arrives_in} min. Want me to add it?", offers=[o])
    if offers and re.match(r"why (?:this|that|the|it|did you|do you|not)\b(?!.*\d)", t) and (reply := await reasons(talk, hit, offers)):
        return reply
    if (len(offers) > 1 or re.search(r"\bor\b|\bcompare\b|\bvs\b|\bversus\b", t)) and re.search(r"\bcompare\b|\bdifference\b|\bor\b.*\b(?:better|cheaper|faster)$|\bwhich (?:one )?(?:is|gives?|has|would)\b.*\b(?:better|best|more|cheaper|faster|value|quicker)\b|\bbetter,", t):
        return await compare(talk, t, hit, offers)
    if not offers:
        return None
    about = re.search(rf"^(?:is|does|do|can|could|will|would|are|what's in|what is in|tell me about|show me this|what about)\b.*{THIS}|^(?:can i|may i) (?:have|eat|get)\b|^(?:show|tell) me (?:about )?this", t)
    if not about or re.search(rf"\b(?:{nlu.UNDO}|add|order)\b", t):
        return None
    (o, i), *_ = await details(talk, hit[:1] or offers[:1])
    d = dishes.get(o.dish_id)
    if not i:
        return blocked(talk, d) if d else None
    plan = nlu.extract(t)
    if plan.exclude and set(plan.exclude) & set(i.allergens):
        bad = " and ".join(sorted(set(plan.exclude) & set(i.allergens))).replace("_", " ")
        return Reply(text=f"{i.name} lists {bad}, so I won't add it. Shall I look for another?", offers=[])
    if plan.max_price < rules.NO_CAP:
        said = re.search(r"\d+", t)[0]
        ok = i.price <= plan.max_price
        text = f"Yes, {i.name} is ₹{i.price}, under ₹{said}." if ok else f"No. {i.name} is listed at ₹{i.price}, above ₹{said}."
        return Reply(text=text + (" Want me to add it?" if ok else " Shall I find something cheaper?"), offers=[o] if ok else [])
    contains = f"lists {', '.join(i.allergens).replace('_', ' ')}" if i.allergens else "lists none of the allergens the menu tracks"
    fresh = "It's available right now. " if re.search(r"\bavailable\b|\bstock\b", t) else ""
    care = " " + CARE if re.search(r"\bsafe\b|\bcontain|\ballerg|\bfree\b|\beat\b", t) else ""
    return Reply(text=f"{fresh}{i.name} from {i.restaurant}: {rules.KIND[i.veg_type]}, ₹{i.price}, about {i.arrives_in} min, spice {i.spice_level}/5. It {contains}.{care} Want me to add it?", offers=[o])  # fmt: skip


def blocked(talk, d):
    """Why a dish that was on screen can't be ordered now."""
    if not d:
        return Reply(text="I can't find that dish on a menu any more. Shall I look again?")
    r = restaurants[d["restaurant_id"]]
    lists = blockers(d, [*talk.p.allergens, *talk.limits.exclude])
    if lists:
        what = " and ".join(lists).replace("_", " ")
        reply = Reply(text=f"{d['name']} contains {what} according to its ingredient list, so I won't add it. Shall I look for another option?")
        reply.kind, reply.facts = "conflict", {"name": d["name"], "what": lists[0]}
    elif not allowed(d, talk.p.diet, []):
        reply = Reply(text=f"{d['name']} is listed as {rules.KIND[d['veg_type']]}, so it doesn't match a {rules.DIETS[talk.p.diet]} diet. I won't add it. Shall I look for another option?")
    elif not r["is_open"]:
        reply = Reply(text=f"{r['name']} is closed right now, so I can't order {d['name']} there. Shall I look for it somewhere else?")
    elif r["city"] != talk.p.city:
        reply = Reply(text=f"{r['name']} doesn't deliver to {talk.p.city}. Shall I look again near you?")
    elif not in_stock(d):
        reply = Reply(text=f"{d['name']} is sold out at {r['name']}. Shall I look for it somewhere else?")
    else:
        return None
    talk.state["ask"] = {"do": "another", "text": plain(d["name"]).lower() if not lists and allowed(d, talk.p.diet, []) else ""}
    return reply


async def reasons(talk, hit, offers):
    """ "Why this dish?" Only what the menu and the user's own limits can show."""
    rows = [x for x in await details(talk, (hit or offers)[:1]) if x[1]]
    if not rows:
        return None
    o, i = rows[0]
    last = (talk.state.get("last") or {}).get("plan")
    plan = nlu.Plan(**last) if last else nlu.Plan()
    why = [f"it's {rules.KIND[i.veg_type]}" if i.veg_type != "egg" else "it lists egg, which your diet allows"]
    if talk.p.allergens and i.allergens_known:
        why.append("it lists none of the allergens you told me about")
    why.append(f"it costs ₹{i.price}" + (f", within {rules.cap_words(plan)}" if plan.max_price < rules.NO_CAP else ""))
    why.append(f"it should arrive in about {i.arrives_in} minutes" + (f", within {plan.max_eta}" if plan.max_eta < 10000 else ""))
    if i.rating:
        why.append(f"diners rate the dish {i.rating} out of 5")
    if plan.sort in ("price", "eta"):
        why.append("I looked for the " + ("lowest price" if plan.sort == "price" else "quickest") + " first")
    tail = "" if i.allergens_known else " The menu doesn't say which allergens it has, so check with the restaurant."
    return Reply(text=f"{i.name} from {i.restaurant}: {'; '.join(why)}.{tail} Nothing is sponsored. Want me to add it?", offers=[o], suggest=["Add it", "Compare two", "Show me another"])


async def compare(talk, t, hit, offers):
    pair = [x for x in await details(talk, (hit + [o for o in offers if o not in hit])[:2]) if x[1]]
    if len(pair) == 1 and len(offers) == 1 and (last := talk.state.get("last")):
        # One pick is on screen, so the next best one for the same request stands beside it.
        plan = nlu.Plan(**last["plan"])
        found = await talk.find(plan, min(plan.max_price, talk.p.budget), limit=100)
        name = rules.base(pair[0][1].name)
        other = next((i for i in found if i.id != pair[0][1].id and rules.base(i.name) != name), None) or next((i for i in found if i.id != pair[0][1].id), None)
        if other:
            pair.append((rules.Offer(dish_id=other.id, name=other.name, restaurant_id=other.restaurant_id), other))
    if len(pair) < 2:
        joiner, plans = nlu.split_dishes(re.sub(r"\b(?:which is better|compare|what'?s? (?:is )?the difference between|with|vs|versus)\b", " or ", t))
        pair = []
        for x in plans if joiner else []:
            found = await talk.find(x, rules.NO_CAP, limit=100)
            name = " ".join(w for w in x.query.split() if w not in nlu.SIZES)
            found = found or await talk.find(x.model_copy(update={"query": name}), rules.NO_CAP, limit=100)
            exact = [i for i in found if plain(i.name).lower() == name] or found
            if exact:
                i = exact[0]
                pair.append((rules.Offer(dish_id=i.id, name=i.name, restaurant_id=i.restaurant_id), i))
        if len(pair) < 2:
            return Reply(text="Which two dishes should I compare? Name them, or ask for a list first.")
    (oa, a), (ob, b) = pair[:2]
    rows = "\n".join(f"{n}. {i.name} · {i.restaurant} · ₹{i.price} · {i.arrives_in} min · spice {i.spice_level}/5 · {rules.stars(i.rating)} · {('lists ' + ', '.join(i.allergens).replace('_', ' ')) if i.allergens else 'no listed allergens'}" for n, i in enumerate((a, b), 1))
    notes = []
    if a.price != b.price:
        low, high = sorted((a, b), key=lambda i: i.price)
        notes.append(f"{low.name} saves ₹{high.price - low.price}")
    if a.arrives_in != b.arrives_in:
        quick, slow = sorted((a, b), key=lambda i: i.arrives_in)
        notes.append(f"{quick.name} is about {slow.arrives_in - quick.arrives_in} min sooner")
    if a.spice_level != b.spice_level:
        notes.append(f"{max((a, b), key=lambda i: i.spice_level).name} is listed as spicier")
    best = min((a, b), key=lambda i: (i.arrives_in, i.price)) if re.search(r"\bfast|\bquick", t) else min((a, b), key=lambda i: (i.price, i.arrives_in))
    why = "if you're in a hurry" if re.search(r"\bfast|\bquick", t) else "if you're not in a hurry" if a.arrives_in != b.arrives_in and best.arrives_in == max(a.arrives_in, b.arrives_in) else "on price" if a.price != b.price else "on time"
    text = f"{rows}\n{'. '.join(notes) or 'They match on price, time and spice'}. I'd choose {best.name} {why}. The menu doesn't list portion size or every ingredient."
    short = f"{'. '.join(notes) or 'They match on price, time and spice'}. I'd choose {best.name} {why}."
    return Reply(text=text, lead=short, cards=[deck.card(i) for i in (a, b)], layout="compare", offers=[oa, ob], suggest=["Add the first one", "Add the second one", "Show me another"])


# Greetings

def pattern(h):
    """The strongest repeat in completed orders, as (kind, name, count), or None."""
    n = len(h["orders"])
    if n < 3:
        return None
    for kind in ("restaurants", "dishes", "cuisines"):
        name, k = h[kind].most_common(1)[0]
        if k * 2 >= n:
            return kind, name, k
    return None


def remembered(talk):
    """One line about this user's own completed orders, or "" when there is nothing fair to say."""
    if talk.account.prefs().get("quiet") or talk.account.serving():
        return ""
    h = talk.account.history()
    if not h["fresh"]:
        return ""
    if found := pattern(h):
        kind, name, _ = found
        return f"You've ordered from {name} quite a few times." if kind == "restaurants" else f"You've often gone for {name}{' dishes' if kind == 'cuisines' else ''}."
    if h["veg_lately"] and talk.p.diet == "nonveg":
        return "You've chosen vegetarian meals recently."
    if len(h["orders"]) >= 5:
        return "You've explored quite a variety lately."
    return f"You had {plain(h['orders'][0].items[0].name)} {ago(h['days'][0])}."


def greet(talk):
    """A short hello built from what is really known. No address is ever mentioned."""
    now = local()
    if talk.turn.context:
        return Reply(text="Hey again! What are you in the mood for?", suggest=rules.STARTERS, kind="greet")
    if "city" in talk.p.unsure:
        return Reply(text="Hey! Let's find something good to eat. Which area should I look in?", suggest=["Set my location"])  # fmt: skip
    hello = "Morning!" if 5 <= now.hour < 11 else "Hey!"
    h = talk.account.history()
    if known := remembered(talk):
        return Reply(text=f"{hello} Welcome back. {known} Fancy something similar, or something different today?", suggest=["My usual", "Something new", "Show me what's open"], kind="greet")  # fmt: skip
    if h["orders"] and not talk.account.prefs().get("quiet"):
        return Reply(text=f"{hello} Welcome back, it's been a while. What are you in the mood for today?", suggest=rules.STARTERS, kind="greet")  # fmt: skip
    ideas = {
        "breakfast": "a crispy dosa, soft idli, or a different breakfast",
        "lunch": f"a {talk.p.city} favourite, a full lunch, or something lighter",
        "snack": f"a quick bite, some street food, or a {talk.p.city} favourite",
        "dinner": "a late-night snack or a proper meal" if now.hour >= 22 or now.hour < 5 else f"a {talk.p.city} favourite, a quick bite, or something completely different",
    }[meal(now.hour)]
    return Reply(text=f"{hello} In the mood for {ideas}? I'm looking in {talk.p.city}. What are you craving?", suggest=rules.STARTERS, kind="greet")  # fmt: skip


HUNGRY = re.compile(r"^(?:(?:hey|hi|hello|yo|bro|so|ugh|okay|ok)[ ,!]*)*(?:i'm |i am |im |we're |we are |feeling |so |really |very |super )*(?:hungry|starving|famished)(?: again| now)?\b(?P<rest>.*)$")


async def hungry(talk):
    """ "I'm hungry" has no dish in it, so ask one useful question and keep any limit."""
    t = nlu.clean(talk.turn.text).rstrip(".!? ")
    m = HUNGRY.match(t)
    if not m or nlu.food_words(t):
        return None
    if talk.now.max_price < rules.NO_CAP:
        talk.keep_limits()
        talk.state["last"] = {"text": "", "plan": nlu.Plan(max_price=talk.now.max_price).model_dump(), "shown": [], "kind": "pick"}
        return Reply(text=f"Let's make that ₹{talk.now.max_price} count. A filling meal, or a couple of snacks? I'll keep the total within ₹{talk.now.max_price}.", suggest=["A filling meal", "Snacks", "Pick something for me"])  # fmt: skip
    if m["rest"].strip(" .,"):
        return None
    if known := remembered(talk):
        return Reply(text=f"{known} Want that again, or shall I find somewhere new nearby?", suggest=["My usual", "Something new"], kind="hungry")  # fmt: skip
    late = local().hour >= 22 or local().hour < 5
    text = "Looking for a late-night snack or a proper dinner? I only show places that are open." if late else "A quick snack or a full meal? I'll look at what's open near you."
    return Reply(text=text, suggest=["Quick snack", "A full meal", "Pick something for me"], kind="hungry")


FEELING = [
    (re.compile(r"^(?:(?:i|i'm|we) )?(?:feel like |want |need |craving |crave |in the mood for )?(?:some |something )?(?:comfort food|comforting|warm and filling)(?: tonight| today| now)?$"), "How about a warm dal and rice meal, or soft idli with sambar? Light or filling?", ["Dal", "Idli sambar", "Pick something for me"]),
    (re.compile(r"^(?:i )?(?:feel like |want |need |craving |i'm craving )?something (?:crispy|crunchy)(?: and (?:spicy|tangy))?$"), "A crispy dosa, or something crunchy and tangy like pani puri or bhel puri?", ["Masala dosa", "Pani puri", "Bhel puri"]),
    (re.compile(r"^i (?:feel like|fancy|could do with|crave|am craving|'m craving) something sweet$"), "Something traditional like gulab jamun or rasmalai, or a chocolate brownie?", ["Gulab jamun", "Rasmalai", "Chocolate brownie"]),
    (re.compile(r"\b(?:don't know|no idea|not sure|can't decide|undecided)\b.*\b(?:what|eat|want|order|get)\b|^(?:i have )?no idea$|^i(?:'m| am) (?:not sure|undecided)$"), "Let's narrow it down: a comforting meal, something crispy and spicy, or a light snack?", ["Comfort food", "Something crispy and spicy", "A light snack", "Pick something for me"]),
    (re.compile(r"\b(?:forget|not in the mood for|no more) [a-z ]+[.,;] *(?:something|anything) indian\b|^something indian$"), "No problem. A light South Indian dish, or a filling North Indian meal?", ["South Indian", "North Indian"]),
]  # fmt: skip


def feeling(talk):
    """A mood rather than a dish: two or three concrete directions, without a search."""
    t = nlu.clean(talk.turn.text).rstrip(".!? ")
    if delegated(t):
        return None
    for pattern_, text, chips in FEELING:
        if pattern_.search(t):
            return Reply(text=text, suggest=chips)
    return None


# "You choose"

DELEGATE = re.compile(
    r"\b(?:get|give|bring|send|find|show|pick|order) me (?:just )?something (?:decent|nice|good|tasty|yummy|great|edible)(?: to eat)?\b(?! (?:with|like|from|and|for|under|below))|\b(?:suggest|recommend|pick|choose|sort out)(?: me)?(?: a| some| my)? (?:nice |good |quick )?(?:breakfast|lunch|dinner|snack|meal)\b|\bwhatever (?:you (?:like|think|want|prefer|feel)|is (?:the )?(?:quickest|fastest|cheapest|best|good))\b|\byou (?:pick|select)\b|\b(?:you )?tell me what's good\b|\bwhat's popular\b|\bwhat's good (?:here|around here|near(?:by| me)?|today|tonight)\b|"
    r"\bsurprise me\b|\b(?:you|just) (?:choose|pick|decide)\b|\b(?:pick|choose|decide|select|suggest|recommend)(?: me)? (?:something|anything|one|a dish|a meal|for me|dinner for me|lunch for me|the (?:fastest|quickest|cheapest|best)(?: one)?)\b|"
    r"\b(?:breakfast|lunch|dinner|snack) (?:ideas?|suggestions?)\b|\bbased on my (?:past |old |previous )?orders\b|\bfrom my past orders\b|\bwhat (?:should|shall|can|do) (?:i|we|you) (?:eat|order|get|have|suggest|recommend|try)\b|\bwhat (?:would|do) you (?:suggest|recommend|pick)\b|\bwhat should i eat\b|"
    r"\b(?:what's|what is|which is|which one is) the best\b|\bany (?:ideas|suggestions|recommendations)\b|\brecommend something\b|\byour (?:pick|choice)\b|"
    r"^(?:the )?(?:fastest|quickest)(?: one| dish| option| thing)?(?: please| near me| nearby)?$|^what(?:'s| is) the (?:fastest|quickest)\b|^(?:give|get|find|send|show) me something (?:cheap|quick|fast)\b|^anything (?:quick|fast|good|nice)\b|"
    r"\bsomething (?:i've|i have) never (?:had|tried|eaten)\b|\b(?:tired|bored|sick) of (?:the )?(?:same|eating)\b|^something (?:new|different|like that|completely different)$|^(?:show me )?something else$|"
    r"\bfind me something\b.*\bnever\b|\b(?:send|get) me food\b|\bi need (?:this|it|food) within\b|^(?:a |some )?(?:filling meal|full meal|quick snack|light snack|snacks?)$|\bcheapest near me\b"
)
ANOTHER = re.compile(r"^(?:(?:no|nah|hmm|ok|okay|please)[ ,]+)*(?:show me |give me |find me |pick |suggest |try )?(?:another(?: one| option| dish)?|a different one|something else|a different (?:dish|option)|next(?: one)?|not (?:that|this)(?: one)?|show more|more options|others?)(?: please)?$")


# "Show me more dishes", "what else is there", "aur dikhao". Every word has to belong to the request.
MORE = {"more", "other", "others", "another", "different", "else", "next", "additional", "aur", "inum", "innum", "vera"}
FOODS = {"dish", "dishes", "option", "options", "item", "items", "food", "foods", "choice", "choices", "suggestions", "results", "ones", "picks", "recommendations"}
ASKING = {"show", "see", "view", "list", "find", "what", "what's", "any", "anything", "something", "dikhao", "dikha", "batao", "kaattu", "kaatu", "kaaminga"}
SMALL = set("some few the me give get please pls can could you i we want need to like would is are there do have got now also and ok okay no nah hmm a one kuch bhi do how about of let 'd".split())
KIND = re.compile(r"\b(?:more|other|different|another)\b")


def more(t):
    """The user wants dishes that were not shown yet. "One more" and "add more" are about the cart."""
    words = set(re.findall(r"[a-z']+", t))
    if not words & MORE or nlu.NEGATED.search(t) or not words <= MORE | FOODS | ASKING | SMALL:
        return False
    if words & FOODS or words & ASKING:
        return True
    return words <= {"more", "please", "next", "others", "give", "me", "some", "ok", "okay"}


async def onward(talk):
    """The next dishes for the last search. Those already shown never come back."""
    t = nlu.clean(talk.turn.text).strip(" .!?")
    last = talk.state.get("last")
    if more(t):
        if last:
            if not talk.turn.offers and talk.account.holding() and not set(re.findall(r"[a-z]+", t)) & (FOODS | ASKING):
                return None  # With a full cart and no list open, "more" can mean a portion.
            return await talk.next_one({**last, "kind": "list"} if set(t.split()) & {"dishes", "options", "items", "choices"} else last)
        return await talk.browse("show me options")
    # "More dosa", "show me more spicy dishes": the same limits, with one thing named again.
    said = nlu.extract(t)
    if not last or not KIND.search(t) or said.restaurant_name or not re.match(r"(?:please |ok(?:ay)? |can you |could you |any |some |show |give |find |see |me |i want |i need )*(?:more|other|different|another)\b", t):
        return None
    if REFINE.match(t) or nlu.NEGATED.search(t) or not (said.query or said.cuisine or said.diet or said.min_spice or said.max_spice < 5):
        return None
    if not talk.turn.offers and talk.account.holding():
        return None
    plan = nlu.Plan(**last["plan"])
    if said.query or said.cuisine:
        plan.query, plan.cuisine = said.query, said.cuisine
    plan.diet = said.diet or plan.diet
    if said.min_spice or said.max_spice < 5:
        plan.min_spice, plan.max_spice = said.min_spice, said.max_spice
    plan.max_price = min(plan.max_price, said.max_price)
    plan.max_eta = min(plan.max_eta, said.max_eta)
    plan.clarify = False
    return await talk.listing(plan, shown=last["shown"])


def delegated(t):
    """The user leaves the choice to Genie. "Order anything" is an order, not a question."""
    if re.search(r"^(?:please )?(?:order|add|buy)\b", t) or nlu.NEGATED.search(t):
        return False
    return bool(DELEGATE.search(t)) and not nlu.extract(t).restaurant_name


async def choose(talk):
    """One grounded suggestion. Nothing goes into the cart."""
    t = nlu.clean(talk.turn.text).rstrip(".!? ")
    last = talk.state.get("last")
    if re.match(r"what(?:'s| is| else is) available(?: now| here| nearby)?$|what (?:options|choices) (?:are there|do i have)", t):
        return await talk.browse("show me restaurants that are open")
    if last and ANOTHER.match(t):
        if talk.account.holding() and not talk.turn.offers:
            return None  # With a full cart and no list open, this means a swap.
        return await talk.next_one(last)
    if last and re.match(r"(?:the |pick the |just the )?(?:fastest|quickest|cheapest)(?: one)?$|pick the (?:fastest|quickest|cheapest|best)", t) and talk.turn.offers:
        return await refine(talk)
    if not delegated(t):
        return None
    if (gap := missing(talk)) and not talk.now.diet:
        return gap
    if "city" in talk.p.unsure:
        return missing(talk, skip=("diet",))
    novel = bool(re.search(r"\bnever\b|\bnew\b|\bdifferent\b|\bsurprise\b|\bsame\b|\bbored\b|\btired\b", t))
    plan = nlu.extract(re.sub(r"\b(?:any ideas|suggestions|recommendations)\b", " ", t))
    if last and last.get("text") == "" and last["kind"] == "pick":
        plan = rules.merge(plan, nlu.Plan(**last["plan"]))
    prefer, lead = (), ""
    if named := re.search(r"\b(breakfast|lunch|dinner|snacks?|brunch)\b", t):
        prefer = MEALS.get(named[1].rstrip("s").replace("brunch", "breakfast"))
    elif re.search(r"\b(?:filling|full) meal\b", t):
        prefer = MEALS["lunch"] + MEALS["dinner"]
    elif re.search(r"\bnow\b|\bshould i (?:eat|have|get)\b", t):
        prefer = MEALS[meal(local().hour)]
    if plan.sort == "rating" and not re.search(r"\bbest\b|\brated\b", t):
        plan.sort = "eta"  # Without a stated aim, the soonest suitable dish wins.
    if not plan.query and not plan.cuisine:
        lead = remembered(talk)
        lead = lead and lead + " "
    if re.search(r"\bmy (?:past |old |previous )?orders\b", t) and (h := talk.account.history())["orders"]:
        prefer = tuple(w for k, _ in h["dishes"].most_common(3) for w in nlu.food_words(k.lower())[-1:])
        plan.diet = plan.diet or ("veg" if h["veg_lately"] else None)
    if novel and lead:
        lead += "Here's something different. "
    return await talk.recommend(plan, prefer=prefer, lead=lead, novel=novel)


def missing(talk, skip=()):
    """Ask for one thing a guest has not said yet. Known facts are never asked again."""
    for slot in talk.p.unsure:
        if slot in skip or slot == "budget":  # A default budget only asks twice, so it can wait.
            continue
        waiting = Pending(slot=slot, text=talk.turn.text[:800])
        if slot == "diet":
            return Reply(text="Happy to choose. Veg or non-veg?", suggest=["Veg", "Non-veg", "Jain"], pending=waiting)
        return Reply(text="Which area should I deliver to?", suggest=["Bengaluru city centre", "Set my location"], pending=waiting)
    return None


REFINE = re.compile(
    r"^(?:(?:please|ok|okay|now|and|actually|just|can you|no)[ ,]+)*(?:"
    r"(?:sort|order|rank|arrange)(?: them| it| these| those| the list)? by (?:the )?(?P<sort>fastest|quickest|time|eta|delivery time|speed|cheapest|price|cost|rating|ratings|best)(?: first)?|"
    r"(?:show |give |pick |find )?(?:me )?(?:the )?(?:(?P<fast>fastest|quickest|faster|quicker)|(?P<cheap>cheapest|cheaper|less expensive)|(?P<top>(?:highly|best|top|better|highest)[ -]?rated))(?: ones?| first| options?| dishes?)?|"
    r"i (?:need|want) (?:it|this|them) (?P<by>(?:with)?in \d+ ?min(?:ute)?s?)|"
    r"(?P<time>(?:up to |within |in |even )?\d+ ?min(?:ute)?s?(?: is| are|'s)? ?(?:okay|ok|fine|works|is enough|too|good|also)?(?: too| then)?)|"
    r"(?P<money>(?:up to |under |below |within )?(?:₹|rs\.? ?)?\d+(?: rupees| rs)?(?: is| are)? (?:okay|ok|fine|works)(?: too| then)?|(?:under|below|within|up to|max) (?:₹|rs\.? ?)?\d+(?: rupees| rs)?(?: only| please)?)|"
    r"(?P<free>(?:any|no) (?:price|budget|time|spice)(?: level| limit)?|(?:any|no) (?:price|time|spice) is (?:ok|okay|fine))|"
    r"(?P<spice>mild(?: ones?)?|(?:less|more) spicy(?: ones?)?|milder|spicier|spicy(?: ones?)?|not spicy)|"
    r"(?P<veg>(?:only |just )?(?:veg|jain|vegetarian)(?: only| ones?| options)?(?: please)?)"
    r")(?: please| instead| then)?$"
)


def free(talk, plan, what):
    """Take back one limit from this search. Saved allergies and diet are never touched here."""
    if "spice" in what:
        plan.min_spice, plan.max_spice = 0, 5
    elif "time" in what:
        plan.max_eta = 10000
        if talk.prior:
            talk.prior.max_eta = 10000
    else:
        plan.max_price, plan.strict = rules.NO_CAP, False
        talk.limits.max_price = rules.NO_CAP
        if talk.prior:
            talk.prior.max_price = rules.NO_CAP
        talk.account.keep_limits({k: v for k, v in talk.account.limits().items() if k not in ("max_price", "strict")})


def filters(plan, p):
    """The limits behind the results on screen. A saved diet or allergy is shown but locked."""
    rows = [{"key": "diet", "label": rules.DIETS[p.diet].capitalize(), "locked": True}]
    rows += [{"key": "allergy", "label": "No " + a.replace("_", " "), "locked": True} for a in p.allergens]
    if plan.diet and plan.diet != p.diet:
        rows.append({"key": "asked", "label": rules.DIETS[plan.diet].capitalize() + " today", "locked": True})
    rows += [{"key": "asked", "label": "No " + a.replace("_", " "), "locked": True} for a in plan.exclude if a not in p.allergens]
    price = "" if plan.max_price >= rules.NO_CAP else f"Under ₹{plan.max_price + 1}" if plan.strict else f"Up to ₹{plan.max_price}"
    time_ = "" if plan.max_eta >= 10000 else f"Within {plan.max_eta} min"
    spice = "Mild" if plan.max_spice <= 2 else "Spicy" if plan.min_spice >= 3 else ""
    return rows + [
        {"key": "price", "label": price, "locked": False},
        {"key": "time", "label": time_, "locked": False},
        {"key": "spice", "label": spice, "locked": False},
    ]


async def refine(talk):
    """Change one thing about the last search and keep the rest: "25 minutes is okay"."""
    last = talk.state.get("last")
    t = nlu.clean(talk.turn.text).rstrip(".!? ")
    m = REFINE.match(re.sub(r"^pick the", "the", t))
    if not last or not m or not (talk.turn.offers or last.get("failed")):
        return None
    plan = nlu.Plan(**last["plan"])
    said = nlu.extract(t)
    sort = m["sort"] or ""
    if m["fast"] or re.match(r"fast|quick|time|eta|deliv|speed", sort):
        plan.sort = "eta"
    elif m["cheap"] or re.match(r"cheap|price|cost", sort):
        plan.sort = "price"
    elif m["top"] or sort:
        plan.sort = "rating"
    elif m["time"] or m["by"]:
        plan.max_eta = int(re.search(r"\d+", m["time"] or m["by"])[0])
    elif m["money"]:
        plan.max_price = said.max_price if said.max_price < rules.NO_CAP else int(re.search(r"\d+", m["money"])[0])
        plan.strict = said.strict
        talk.account.keep_limits({**talk.account.limits(), "max_price": plan.max_price, "strict": plan.strict})
        talk.limits.max_price, talk.limits.strict = plan.max_price, plan.strict
    elif m["free"]:
        free(talk, plan, m["free"])
    elif m["spice"]:
        shown = [dishes[o.dish_id]["spice_level"] for o in talk.turn.offers if o.dish_id in dishes]
        level, word = shown[0] if shown else 3, m["spice"]
        plan.min_spice, plan.max_spice = (
            (0, max(0, level - 1)) if re.match(r"less|milder", word)
            else (min(5, level + 1), 5) if re.match(r"more|spicier", word)
            else (4, 5) if word.startswith("spicy") else (0, 2)
        )  # fmt: skip
    elif m["veg"]:
        plan.diet = said.diet
    plan.clarify = False
    single = last["kind"] == "pick" or re.search(r"^(?:pick |just )?the (?:fastest|quickest|cheapest)", t)
    if single:
        return await talk.recommend(plan)
    return await talk.listing(plan, talk.account.holding() and "")
