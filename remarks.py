"""Notes on food and delivery: what may be written, and where it is kept. Used by chat and page.

A note is plain text for a person to read. It is never sent to a model, never makes a blocked dish
allowed, and never promises what the menu doesn't offer. Saving one ends any open checkout.
"""

import re
import secrets
import unicodedata

import commerce
import nlu
import store
from domain import PolicyError
from store import transaction

MAX_NOTE = 200
PAID = re.compile(
    r"\b(?:extra|additional|more|double) (cheese|butter|ghee|paneer|chicken|mutton|meat|eggs?|prawns?|"
    r"chutney|sambar|gravy|sauce|toppings?|rice|roti|naan|raita)\b"
)
JOINERS = "\u200c\u200d"  # Hindi and Tamil spelling needs these two invisible characters.


def tidy(text):
    """One line of visible text in any script. A note that is too long is refused, never cut."""
    seen = "".join(
        c if c in JOINERS or not unicodedata.category(c).startswith("C") else " "
        for c in unicodedata.normalize("NFC", text or "")
    )
    seen = re.sub(r"\s+", " ", seen).strip()
    if len(seen) > MAX_NOTE:
        raise PolicyError(
            f"A note can have up to {MAX_NOTE} characters and this one has {len(seen)}. It isn't saved."
        )
    return seen


def screen(text):
    """Refuse what a kitchen note can't do: protect from an allergy or order a paid extra."""
    t = nlu.clean(text)
    if nlu.allergies(text)[0] or re.search(r"\ballerg|\bintoleran", t):
        raise PolicyError(
            "A note can't protect you from an allergy, so I haven't saved it. Add the allergy to "
            "your preferences, or tell me in chat, and I'll check every dish for it."
        )
    if m := PAID.search(t):
        raise PolicyError(
            f"The menu has no option or price for extra {m[1]}, so I can't promise it or put it in "
            "a note. Nothing changed."
        )
    return text


def food_note(text):
    return screen(tidy(text))


def mark(cart, line, text, quantity=None):
    """Put a note on one line, or on some of its portions. Returns the line that now has it.

    The number of portions never changes. An empty text removes the note.
    """
    dish, _, tag = line.partition(":")
    marks = cart.marks(dish)
    here = next((m for m in marks if m["id"] == tag), None)
    plain = cart.lines.get(dish, 0) - sum(m["quantity"] for m in marks)
    have = here["quantity"] if here else 0 if tag else plain
    if not have:
        raise PolicyError("That line is no longer in the cart. Nothing changed.")
    n = have if quantity is None else quantity
    if not 1 <= n <= have:
        raise PolicyError(f"There {'is' if have == 1 else 'are'} only {have} on that line.")
    if here:
        here["quantity"] -= n
    if text:
        same = next((m for m in marks if m["text"] == text), None)
        if same:
            same["quantity"] += n
            tag = same["id"]
        else:
            tag = tag if here and not here["quantity"] else secrets.token_hex(3)
            marks.append({"id": tag, "text": text, "quantity": n})
    cart.notes[dish] = [m for m in marks if m["quantity"]]
    return f"{dish}:{tag}" if text else dish


def edit(uid, number, change):
    """Load one cart, change its notes, check the whole cart and store it in one transaction."""
    with transaction(True) as db:
        commerce.known_cart(db, uid, number)
        _, p, cart = store.user(db, uid, number)
        if not cart.busy:
            raise PolicyError("Your cart is empty, so there is nothing to add a note to.")
        done = change(cart)
        result = commerce.snapshot(p, cart)
        commerce.save(db, uid, cart)
        result.carts = commerce.summaries(db, uid)
        return commerce.with_delivery(db, uid, result), done


def note_item(uid, line, text, quantity=None, cart=0):
    text = food_note(text)
    return edit(uid, cart, lambda c: mark(c, line, text, quantity))


def note_kitchen(uid, text, cart=0):
    text = food_note(text)

    def change(c):
        c.kitchen = text

    return edit(uid, cart, change)[0]


def note_delivery(uid, text):
    """For the rider, not the kitchen. It goes along with the next order and no other."""
    text = tidy(text)
    with transaction(True) as db:
        prefs = store.recall(db, uid)[0]
        prefs.pop("note", None)
        store.retain(db, uid, prefs={**prefs, **({"note": text} if text else {})})
        commerce.revoke(db, uid)
    return text


def set_line(uid, line, quantity, cart=0):
    """Change the number of portions on one line and leave the dish's other lines alone."""
    dish, _, tag = line.partition(":")
    with transaction() as db:
        found = store.user(db, uid, cart)[2]
    marks = found.marks(dish)
    here = next((m for m in marks if m["id"] == tag), None)
    noted = sum(m["quantity"] for m in marks)
    had = here["quantity"] if here else 0 if tag else found.lines.get(dish, 0) - noted
    if not had:
        raise PolicyError("That line is no longer in the cart. Nothing changed.")
    whole = found.lines[dish] - had + quantity
    if not whole:
        return commerce.add_to_cart(uid, dish, action="remove", cart=cart)
    if quantity > had:  # More food goes through the usual checks for limits and stock.
        commerce.add_to_cart(uid, dish, quantity - had, action="add", cart=cart)

    def change(c):
        now = c.marks(dish)
        for m in now:
            if m["id"] == tag:
                m["quantity"] = quantity
        c.notes[dish] = [m for m in now if m["quantity"]]
        c.lines[dish] = whole

    return edit(uid, cart, change)[0]
