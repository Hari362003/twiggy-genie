"""Finds notes for the kitchen or the rider in a message and saves them through remarks.py.

"Make the dosa extra spicy and don't ring the bell" holds two notes and no food request. A note
is only ever a note: it adds no dish, and a wish the menu can't promise is said to be one.
"""

import re

import commerce
import nlu
import remarks
import rules
from rules import Reply

SAVED = "Request saved, subject to restaurant availability."
SPLIT = re.compile(r"\s*(?:[,;.!]+(?:\s+|$)|\b(?:and|but|also|then|plus)\b)\s*", re.I)
ASIDE = r"(?:please|also|and|just|actually|ok|okay|yes|hey|genie|can you|could you|will you|would you|i want|i'd like|i would like|today|tonight|this time|now|for today|for me|thanks|too|as well)"

# How food can be prepared. The first group needs a word such as "extra" to count on its own.
TASTE = r"(?:(?:extra|very|super|really|not too|not very|too|a bit|a little|slightly|medium|mildly) (?:spicy|hot|mild|crispy|crisp|oily|salty|sweet|soft|dry))"
LESSER = r"(?:(?:less|more) (?:spicy|oily|salty|sweet|crispy)|milder|spicier)"
PLAIN = r"(?:spicy|mild|crispy|crisp|soft|dry|well done|hot)"
STUFF = r"(?:(?:less|more|extra|no|low) (?:oil|salt|sugar|spice|spices|chilli|chillies|masala|pepper|ghee on top)|(?:no|without)(?: any)? (?:onions?|garlic|coriander|cilantro|curry leaves|tomato(?:es)?|capsicum|raisins|cashew garnish))"
PREP = rf"(?:{TASTE}|{STUFF})"
MAKE = r"(?:make|keep|cook|prepare|do|have|get|want|turn)"
ONE = r"(?:just |only )?(?:one|1|a single one) of (?:the |my |these |those |them\b)?(?:two |three |four |\d+ )?"

DELIVERY = [
    r"(?:please )?(?:don't|do not|no need to|never) (?:ring|call|knock|buzz|honk|press)\b.*",
    r"(?:please )?(?:leave|drop|keep|hand) (?:it|them|the (?:food|order|bag|parcel|delivery)|my (?:food|order)) (?:at|with|near|outside|by|to|on)\b.*",
    r"(?:please )?(?:call|ring|text|message) me (?:when|once|before|on)\b.*",
    r"(?:please )?(?:ring|knock)(?: on)? the (?:door ?)?bell\b.*",
    r"(?:the )?gate code (?:is )?\w+.*",
    r"(?:please )?(?:tell|ask) the (?:rider|driver|delivery (?:person|guy|partner|boy))\b.*",
]
PACKING = [
    r"(?:please )?pack\b.*",
    r"(?:please )?(?:keep|put) .+ (?:separate|separately|in (?:a )?separate (?:box|container|pack)s?)",
    r"(?:please )?(?:no|don't (?:send|include|add|give)|do not (?:send|include|add|give)|skip(?: the)?|without) (?:any )?(?:plastic )?(?:cutlery|spoons?|forks?|plastic|napkins|straws?)\b.*",
    r"(?:please )?(?:tell|ask) the (?:kitchen|restaurant|chef|cook)\b.*",
]
EXPLICIT = re.compile(
    r"^(?:please |can you |could you )?(?:(?:add|put|write|leave|save|set|change|update|edit)(?: an?| the| my| this)? )?"
    r"(?P<kind>delivery|kitchen|cooking|restaurant|packing|rider)?\s*(?:note|remark|instructions?|request)s?"
    r"(?: (?:for|to|on|with|about) (?:the |my )?(?P<target>[^:]{1,60}?))?\s*(?:(?::|-|\bthat says\b|\bsaying\b)\s*(?P<text>.+))?$",
    re.I | re.S,
)
DROP = re.compile(
    r"\b(?:remove|delete|clear|drop|forget|cancel|take off)(?: the| my| that| this| all)*(?P<what>.*?)\b(?:notes?|remarks?|instructions?)\b(?P<on>.*)$"
)
SEARCH = r"\b(?:something|anything|find|show|suggest|recommend|options?|dishes|which|what|pick|swap|replace|cheaper|faster)\b"


class Remark:
    """One note that was asked for. target says which dishes: words, "it", "one", "other" or ""."""

    def __init__(self, kind, text, words=(), target="", some=False):
        self.kind, self.text, self.words = kind, text, list(words)
        self.target, self.some = target, some
        # "Make it less spicy" asks for a milder dish, unless that dish already has a note.
        self.swap = target == "it" and not words and bool(re.fullmatch(LESSER, text.lower()))


def written(text):
    """The note as it will be stored: the user's words, tidied, with a capital."""
    text = re.sub(rf"^(?:{ASIDE}[ ,]+)+|(?:[ ,]+{ASIDE})+$", "", text.strip(" .!,;"), flags=re.I).strip(" .!,;")
    return text[:1].upper() + text[1:]


def prep_of(clause):
    """(what to do, dish words, target, some) when a clause is about how to cook, else None."""
    c = re.sub(rf"^(?:{ASIDE}[ ,]+)+|(?:[ ,]+{ASIDE})+$", "", nlu.clean(clause)).strip(" .!?")
    if m := re.fullmatch(rf"(?:don't|do not) {MAKE} (?P<who>.*?)\s*\btoo (?P<how>spicy|hot|oily|salty|sweet)", c):
        return "Not too " + m["how"], *aim(m["who"])
    if re.search(r"\b(?:don't|do not|never|not) (?:make|add|want|put|do|keep|cook)\b", c) or re.search(SEARCH, c):
        return None
    if m := re.fullmatch(rf"{MAKE} (?P<who>.+?) (?:with )?(?P<how>{PREP}|{LESSER}|{PLAIN})", c):
        words, target, some = aim(m["who"])
        if words or target:
            return m["how"], words, target, some
    if m := re.fullmatch(rf"(?:with )?(?P<how>{PREP})(?: (?:on|for|in) (?P<who>.+))?", c):
        return m["how"], *aim(m["who"] or "")
    if m := re.fullmatch(rf"(?P<who>.*?\b(?:one|other|second|first|rest)\b.*?) (?:is |should be )?(?P<how>{PREP}|{LESSER}|{PLAIN})", c):
        return m["how"], *aim(m["who"])
    return None


def aim(who):
    """What "the other dosa" or "one of them" points at."""
    some = bool(re.search(rf"^{ONE}", who)) or bool(re.match(r"(?:just |only )?one\b(?! of)(?! more)", who) and not re.match(r"one$", who))
    words = nlu.food_words(re.sub(ONE, " ", who))
    if re.search(r"\b(?:other|rest)\b", who):
        return words, "other", False
    if re.search(r"\bthat one\b", who):
        return words, "noted", False
    if re.search(r"\b(?:all|both|everything|every one|each)\b", who):
        return words, "all", False
    if m := re.search(rf"\b({'|'.join(rules.ORDINALS)})\b", who):
        return words, m[1], False
    if some:
        return words, "one", True
    return words, "it" if re.search(r"\b(?:it|this|that|mine|them|these|(?:the|my) (?:placed )?(?:dish|food|order))\b", who) else "", False


def read(text):
    """(remarks, the rest of the message). The rest keeps its own words and order."""
    found, rest = [], []
    clauses = [c for c in SPLIT.split(text.replace("’", "'")) if c and c.strip()]
    for clause in clauses:
        t = nlu.clean(clause).strip(" .!?")
        t = re.sub(rf"^(?:{ASIDE}[ ,]+)+", "", t)
        if any(re.fullmatch(p, t) for p in DELIVERY):
            found.append(Remark("delivery", written(clause)))
        elif any(re.fullmatch(p, t) for p in PACKING):
            found.append(Remark("kitchen", written(clause)))
        elif prep := prep_of(clause):
            how, words, target, some = prep
            found.append(Remark("item", written(how), words, target, some))
        else:
            rest.append(clause)
    if not found:
        inside = re.search(r"\b(?:with |but |, ?)?(extra spicy|extra crispy|not too spicy|less oil|less salt|less sugar|no sugar|extra mild)\b", text, re.I)
        t = nlu.clean(text)
        if inside and nlu.food_words(t.replace(inside[1].lower(), " ")) and not re.search(SEARCH, t) and not nlu.question(text):
            food = nlu.food_words(t.replace(inside[1].lower(), " "))
            found.append(Remark("item", written(inside[1]), food))
            rest = [text[: inside.start()] + " " + text[inside.end() :]]
    return found, re.sub(r"\s+", " ", ", ".join(rest)).strip()


# Which lines


def label(i):
    return f"{i.name} ({i.note})" if i.note else i.name


def lines_for(r, remark, items, noted=""):
    """The lines a remark can mean: one is an answer, several are a question."""
    mine = [i for i in items if not i.who]
    if remark.target == "noted" and noted:
        if hit := [i for i in mine if i.line == noted]:
            return hit
    words = remark.words
    hit = [i for i in mine if all(w in i.name.lower() for w in words)] if words else mine
    if words and not hit:
        return []
    if remark.target == "other":
        hit = [i for i in hit if i.line != noted and not i.note] or [i for i in hit if i.line != noted]
    elif remark.target in rules.ORDINALS and len(hit) > 1:
        n = rules.ORDINALS[remark.target]
        hit = hit[n : n + 1]
    elif remark.target == "it" and noted and len(hit) > 1:
        hit = [i for i in hit if i.line == noted] or hit
    exact = [i for i in hit if words and rules.base(i.name) == " ".join(words)]
    return exact or hit


def which(remark, hit):
    """Ask once which dish is meant. The answer finishes the same request."""
    names = list(dict.fromkeys(label(i) for i in hit))
    how = remark.text[:1].lower() + remark.text[1:]
    return Reply(text=f"Which dish should I note “{how}” for: {', '.join(names[:-1])} or {names[-1]}? Nothing has changed yet.", suggest=[*names[:4]])


def fits(remark):
    """The question left open for the next message."""
    return {"do": "note", "text": remark.text, "some": remark.some}


async def handle(talk, notes):
    """Save every note in this message. Returns a reply, or None when food talk remains.

    talk.turn.text is cut down to what is left. notes collects what to tell the user first.
    """
    turn, t = talk.turn, nlu.clean(talk.turn.text).strip()
    if nlu.question(turn.text) and not re.match(r"(?:can|could|will|would) you\b", t):
        return None
    if reply := await explicit(talk, t, notes):
        return reply
    found, rest = read(turn.text)
    if not found:
        return None
    if any(x.swap for x in found) and not any(i.note and i.line == talk.state.get("noted") for i in (await talk.call("view_cart")).items):
        return None
    if any(remarks.PAID.search(nlu.clean(x.text)) for x in found if x.kind != "delivery"):
        return None  # The menu has no paid extras. answers.custom says so.
    if not talk.account.holding():
        talk.account.refocus()
    holding = talk.account.holding()
    wish = [x for x in found if x.kind == "item"]
    order_food = bool(nlu.food_words(nlu.clean(rest))) and not nlu.NEGATED.search(nlu.clean(rest))
    if wish and not holding and not order_food and not talk.turn.offers and not wish[0].words:
        if len(found) == 1 or not rest:
            others = [x for x in found if x.kind != "item"]
            if not others:
                return None  # Nothing to put a note on. The usual answers explain that.
    if wish and not holding and order_food and re.search(r"^(?:no|without)\b", wish[0].text.lower()):
        return None  # "Masala dosa without onion" is a question of what the menu can verify.
    said, asked = [], None
    for x in found:
        if x.kind == "delivery":
            said.append(save_delivery(talk, x.text))
        elif x.kind == "kitchen":
            said.append(save_kitchen(talk, x.text) if holding else hold(talk, x))
        elif order_food and not (x.words and holding and await present(talk, x)):
            x.words = x.words or nlu.food_words(nlu.clean(rest))
            said.append(hold(talk, x))
        elif not holding:
            if len(turn.offers) == 1 and not x.words:
                x.words = nlu.food_words(turn.offers[0].name.lower())
            said.append(hold(talk, x))
        else:
            answer = await save_item(talk, x)
            if isinstance(answer, Reply):
                asked = answer
            else:
                said.append(answer)
    if asked:
        asked.text = " ".join([*said, asked.text])
        return asked
    if rest and re.search(r"[a-z0-9]", nlu.clean(rest)) and not nlu.full(rf"(?:{ASIDE}\s*)+", nlu.clean(rest)):
        notes.extend(said)
        turn.text, turn.confirmation_id = rest, ""
        return None
    reply = await shown(talk, " ".join(said))
    if talk.state.get("wanted") and turn.offers:  # The dish is still on offer.
        reply.offers, reply.suggest = turn.offers, ["Add it", "Show me another"]
    return reply


async def present(talk, x):
    r = await talk.call("view_cart")
    return bool(lines_for(r, x, r.items))


def save_delivery(talk, text):
    kept = remarks.note_delivery(talk.account.uid, text)
    talk.trace("save_note", "save_note(delivery) → saved")
    return f"Saved for your next delivery: “{kept}”. It goes with the order, not to the kitchen, and this demo has no rider to read it."


def save_kitchen(talk, text):
    r = remarks.note_kitchen(talk.account.uid, text)
    talk.trace("save_note", "save_note(kitchen) → saved")
    return f"Kitchen note for this order: “{r.kitchen_note}”. {SAVED}"


def hold(talk, x):
    """Keep a note for a dish that isn't in the cart yet. It never adds the dish."""
    talk.state["wanted"] = [*talk.state.get("wanted", []), {"kind": x.kind, "text": x.text, "words": x.words}][-3:]
    what = " ".join(x.words) or "dish"
    where = f"the {what}" if x.kind == "item" else "the order"
    return f"I'll put “{x.text}” on {where} when you add it."


async def save_item(talk, x):
    """One line gets the note, or a question comes back."""
    r = await talk.call("view_cart")
    hit = lines_for(r, x, r.items, talk.state.get("noted", ""))
    if not hit:
        return f"There's no {' '.join(x.words)} in your cart, so I haven't noted “{x.text}”."
    if len(hit) > 1 and x.target != "all":
        talk.state["ask"] = fits(x)
        return which(x, hit)
    return " ".join([apply(talk, i, x) for i in hit])


def apply(talk, i, x):
    n = 1 if x.some and i.quantity > 1 else i.quantity
    r, line = remarks.note_item(talk.account.uid, i.line, x.text, n)
    talk.state["noted"] = line
    talk.trace("save_note", f"save_note({i.name}) → saved")
    if i.note:
        return f"I changed the note on {n} × {i.name} to “{x.text}”. {SAVED}"
    left = i.quantity - n
    tail = f" and left the other {'one' if left == 1 else left} unchanged" if left else ""
    care = " The menu has no option for that, so I can't promise it." if re.match(r"(?:no|without)\b", x.text.lower()) else ""
    return f"I've marked {n} × {i.name} “{x.text}”{tail}. {SAVED}{care}"


async def shown(talk, lead):
    """The cart after a note. An open checkout needs a fresh look and a new yes."""
    r = await talk.call("view_cart")
    if not r.items:
        return Reply(text=lead)
    if talk.turn.confirmation_id:
        reply = await talk.show()
        reply.text = f"{lead} Please review it again.\n{reply.text}"
        reply.lead = reply.lead and f"{lead} {reply.lead}"
        reply.kind = ""
        return reply
    reply = await talk.done(r, lead)
    reply.kind = ""
    return reply


async def answered(ask, talk):
    """ "The dosa" after "which dish should I make extra spicy?"."""
    t = nlu.clean(talk.turn.text).strip(" .!?")
    r = await talk.call("view_cart")
    mine = [i for i in r.items if not i.who]
    hit = [i for i in mine if t == label(i).lower() or t == i.name.lower() and not i.note]
    if not hit:
        words, target, some = aim(t)
        ask["some"] = ask["some"] or some
        if not words and not target:
            return None
        if len(t.split()) > 6 or re.search(rf"\b(?:{nlu.ACT})\b", t):
            return None  # Something else was asked instead.
        hit = lines_for(r, Remark("item", ask["text"], words, target), mine)
        if target == "all":
            return await shown(talk, " ".join(apply(talk, i, Remark("item", ask["text"], some=False)) for i in hit))
    x = Remark("item", ask["text"], some=ask["some"])
    if len(hit) != 1:
        if not hit:
            return None
        talk.state["ask"] = ask
        return which(x, hit)
    return await shown(talk, apply(talk, hit[0], x))


async def explicit(talk, t, notes):
    """ "Add a note to the dosa: extra crispy", "delivery note: gate 2" and "remove the note"."""
    own = (talk.turn.spoken or talk.turn.text).strip()
    if m := DROP.search(t):
        return await dropped(talk, m)
    m = EXPLICIT.match(own)
    if not m or not (m["text"] or m["kind"] or re.match(r"(?:please )?(?:add|put|write|leave|edit|change)", own, re.I)):
        return None
    kind, target, text = (m["kind"] or "").lower(), nlu.clean(m["target"] or ""), m["text"]
    if not kind and re.search(r"\b(?:rider|driver|delivery)\b", target):
        kind = "delivery"
    if not kind and re.search(r"\b(?:kitchen|restaurant|order|chef|whole)\b", target):
        kind = "kitchen"
    if not text:
        return Reply(text="What should the note say? You can type it here, for example “add a note to the dosa: extra crispy”, or write it in the cart.", open="note" if talk.account.holding() else "")
    if kind in ("delivery", "rider"):
        return await shown(talk, save_delivery(talk, text))
    if nlu.allergies(text)[0]:
        # The allergy itself matters more than the note, so it is saved as an allergy.
        notes.append("A note can't protect you from an allergy, so I haven't added one.")
        talk.turn.text = text[:800]
        return None
    if not talk.account.holding():
        return Reply(text="Your cart is empty, so there is nothing to add a note to. What would you like?")
    if kind in ("kitchen", "restaurant", "packing", "cooking") and not nlu.food_words(target):
        return await shown(talk, save_kitchen(talk, text))
    x = Remark("item", text.strip(), *aim(target))
    answer = await save_item(talk, x)
    return answer if isinstance(answer, Reply) else await shown(talk, answer)


async def dropped(talk, m):
    what, on = m["what"] + " " + m["on"], nlu.food_words(m["on"] + " " + m["what"])
    uid = talk.account.uid
    if re.search(r"\b(?:delivery|rider|bell)\b", what):
        had = talk.account.prefs().get("note")
        remarks.note_delivery(uid, "")
        return await shown(talk, "Delivery instructions removed." if had else "There were no delivery instructions.")
    r = await talk.call("view_cart")
    if re.search(r"\b(?:kitchen|order|packing)\b", what) and not on:
        if not r.kitchen_note:
            return Reply(text="There is no kitchen note on this order.")
        remarks.note_kitchen(uid, "")
        return await shown(talk, "Kitchen note removed.")
    noted = [i for i in r.items if i.note and all(w in i.name.lower() for w in on)]
    noted = [i for i in noted if i.line == talk.state.get("noted")] or noted if len(noted) > 1 else noted
    if not noted:
        if r.kitchen_note and not on:
            remarks.note_kitchen(uid, "")
            return await shown(talk, "Kitchen note removed.")
        return Reply(text="There's no note to remove. Your cart is unchanged.") if r.items else None
    if len(noted) > 1:
        return Reply(text="Which note should I remove: " + " or ".join(label(i) for i in noted) + "?", suggest=[f"Remove the note from the {i.name}" for i in noted])
    i = noted[0]
    remarks.note_item(uid, i.line, "")
    talk.state.pop("noted", None)
    return await shown(talk, f"Removed the note “{i.note}” from {i.quantity} × {i.name}.")


async def attach(talk, reply, notes):
    """A held note goes on its dish once that dish is added, and is dropped with another one."""
    held = talk.state.get("wanted")
    if not held or not talk.wrote or not reply.result or not reply.result.items:
        return
    talk.state.pop("wanted")
    notes[:] = [n for n in notes if not n.startswith("I'll put “")]  # It is done now.
    said, r = [], reply.result
    reply_was = r
    for x in held:
        if x["kind"] == "kitchen":
            r = remarks.note_kitchen(talk.account.uid, x["text"], r.cart)
            said.append(f"Kitchen note: “{x['text']}”.")
            continue
        mine = [i for i in r.items if not i.who and not i.note]
        hit = [i for i in mine if all(w in i.name.lower() for w in x["words"])]
        if len(hit) > 1:
            talk.state["ask"] = {"do": "note", "text": x["text"], "some": False}
            said.append(f"Which dish should I note “{x['text']}” for: {' or '.join(i.name for i in hit)}?")
        elif hit:
            n = min(hit[0].quantity, max(1, talk.now.quantity if talk.now.counted else 1))
            r, talk.state["noted"] = remarks.note_item(talk.account.uid, hit[0].line, x["text"], n, r.cart)
            said.append(f"Kitchen note on {n} × {hit[0].name}: “{x['text']}”, subject to restaurant availability.")
        else:
            said.append(f"I dropped the note “{x['text']}”, because this is a different dish.")
    talk.trace("save_note", "save_note → " + ("saved" if said else "nothing"))
    fresh = commerce.view_cart(talk.account.uid, r.cart)
    reply.result, reply.kind = fresh, "note"
    reply.text = " ".join(said) + "\n" + reply.text.replace(rules.summary(reply_was), rules.summary(fresh))
    reply.lead = reply.lead and " ".join(said) + " " + reply.lead
