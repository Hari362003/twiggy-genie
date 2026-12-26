"""Changes to a placed order while its window is open.

One service for the page and the chat. A review stores what was shown next to the order's
revision. Confirming checks the deadline, the revision and every rule again inside the write
transaction, then updates the same order once. The order is untouched until that moment.
"""

import json
import secrets
import time
from typing import Annotated

from pydantic import BaseModel, Field

import commerce
import remarks
import store
from domain import Change, Item, Order, PolicyError, allowed, broken, dishes, later, restaurants
from lifecycle import editable, status
from store import Cart, digest, transaction

PREFIX = "amend-"
REVIEW_SECONDS = 300
OVER = "The time to change this order is over. It continues as you last confirmed it."


class Line(BaseModel):
    dish_id: str = Field(max_length=20)
    quantity: Annotated[int, Field(ge=1, le=99)]
    note: str = Field("", max_length=2000)  # remarks.tidy gives the readable refusal.


class Draft(BaseModel):
    """The host's own dishes and notes as they should be. Friends' dishes are not part of it."""

    items: list[Line] = Field([], max_length=60)
    kitchen_note: str = Field("", max_length=2000)
    delivery_note: str = Field("", max_length=2000)


class Review(BaseModel):
    ok: bool = True
    error: str | None = None
    order: Order | None = None  # The order as it is confirmed now.
    items: list[Item] = []
    kitchen_note: str = ""
    delivery_note: str = ""
    lines: list[str] = []  # What would change, in words.
    total: int = 0
    difference: int = 0
    arrives_in: int = 0
    warnings: list[str] = []
    confirmation_id: str | None = None
    expires_at: float | None = None
    needs_extra_confirmation: bool = False
    extra_confirmation_reasons: list[str] = []
    applied: bool = False  # True once the change is saved, also for a repeated confirmation.


def is_ticket(value):
    return value.startswith(PREFIX)


def draft_of(order):
    return Draft(
        items=[Line(dish_id=i.id, quantity=i.quantity, note=i.note) for i in order.items if not i.who],
        kitchen_note=order.kitchen_note,
        delivery_note=order.delivery_note,
    )


def load(db, uid, order_id):
    row = db.execute("SELECT * FROM orders WHERE uid=? AND id=?", (uid, order_id)).fetchone()
    if not row:
        raise PolicyError("Order not found.")
    return row


def must_be_open(row):
    if editable(row):
        return
    now = status(row)
    if now == "CANCELLED":
        raise PolicyError("This order was cancelled, so it can't be changed.")
    raise PolicyError(f"{OVER} It is {now.replace('_', ' ').lower()} now.")


def basket(db, row, order, draft):
    """The order as a cart, so that the same rules check it as before checkout."""
    cart = Cart(order.cart, people=order.people)
    for x in draft.items:
        if x.dish_id not in dishes:
            raise PolicyError("Unknown dish.")
        cart.lines[x.dish_id] = cart.lines.get(x.dish_id, 0) + x.quantity
        if cart.lines[x.dish_id] > 99:
            raise PolicyError("Maximum 99 per dish.")
        if text := x.note.strip():
            marks = cart.notes.setdefault(x.dish_id, [])
            marks.append({"id": secrets.token_hex(3), "text": text, "quantity": x.quantity})
    cart.kitchen = draft.kitchen_note
    group = db.execute("SELECT * FROM groups WHERE order_id=?", (row["id"],)).fetchone()
    if group:
        cart.group = store.group(db, group)
    return cart


def check(db, uid, row, draft):
    """Everything that must hold for this draft now. Returns (current order, checked result)."""
    must_be_open(row)
    order = commerce.revive(row)
    known = {i.note for i in order.items}
    for x in draft.items:
        x.note = x.note if x.note in known else remarks.food_note(x.note)
    if draft.kitchen_note != order.kitchen_note:
        draft.kitchen_note = remarks.food_note(draft.kitchen_note)
    draft.delivery_note = remarks.tidy(draft.delivery_note)
    cart = basket(db, row, order, draft)
    if not cart.count:
        raise PolicyError("That would leave nothing in the order. Cancel the order instead.")
    place = order.items[0].restaurant_id
    terms = json.loads(row["terms"])
    p = store.eater(db, uid, cart).model_copy(update=terms.get("point", {}))
    for key in cart.lines:
        d = dishes[key]
        if d["restaurant_id"] != place:
            other = restaurants[d["restaurant_id"]]["name"]
            raise PolicyError(f"{d['name']} is from {other}. A different restaurant needs a separate order.")
        if not allowed(d, p.diet, p.allergens):
            raise PolicyError(f"{d['name']} doesn't fit the diet or allergies saved now. Take it out to continue.")
    result = commerce.snapshot(p, cart)
    limits = terms.get("limits", {})
    if issue := broken(limits, result.items, result.total):
        raise PolicyError(issue.replace("Your cart is", "The order would be"))
    result.delivery_note = draft.delivery_note
    result.warnings = later(limits, result.items)
    return order, result


def compared(order, result):
    """The difference in plain words, one line each."""

    def table(items):
        found = {}
        for i in items:
            key = (i.id, i.who, i.note)
            found[key] = (i.name, found.get(key, (0, 0))[1] + i.quantity, i.price)
        return found

    old, new = table(order.items), table(result.items)
    out = []
    for key in list(dict.fromkeys([*old, *new])):
        name, n, price = new.get(key) or (*old[key][:1], 0, old[key][2])
        was = old.get(key, (0, 0))[1]
        what = name + (f" ({key[2]})" if key[2] else "")
        if n > was:
            out.append(f"Add {n - was} × {what} · ₹{price} each")
        elif n < was:
            out.append(f"Remove {was - n} × {what}")
        elif price != old[key][2]:
            out.append(f"{name} now costs ₹{price}, it was ₹{old[key][2]}")
    for label, a, b in (
        ("Kitchen note", order.kitchen_note, result.kitchen_note),
        ("Delivery instructions", order.delivery_note, result.delivery_note),
    ):
        if a != b:
            out.append(f"{label}: “{b}”" if b else f"{label} removed")
    return renamed(out, order, result)


def renamed(out, order, result):
    """ "Remove 1 × Dosa, add 1 × Dosa (Mild)" is only a new note, so say that."""
    count = lambda items, k: sum(i.quantity for i in items if (i.id, i.who) == k)  # noqa: E731
    keys = dict.fromkeys((i.id, i.who) for i in result.items)
    for k in keys:
        if count(order.items, k) != count(result.items, k):
            continue
        name = next(i.name for i in result.items if (i.id, i.who) == k)
        mine = [x for x in out if x.startswith(("Add ", "Remove ")) and f"× {name}" in x]
        if not mine:
            continue
        notes = [f"{i.quantity} × {name}: " + (f"“{i.note}”" if i.note else "no note") for i in result.items if (i.id, i.who) == k]
        at = out.index(mine[0])
        out = [x for x in out if x not in mine]
        out.insert(at, "Kitchen note for " + ", ".join(notes))
    return out


def basis(result):
    return commerce.basis(result)


def shown(order, result):
    return Review(
        order=order,
        items=result.items,
        kitchen_note=result.kitchen_note,
        delivery_note=result.delivery_note,
        lines=compared(order, result),
        total=result.total,
        difference=result.total - order.total,
        arrives_in=max(i.arrives_in for i in result.items),
        warnings=result.warnings,
        needs_extra_confirmation=result.needs_extra_confirmation,
        extra_confirmation_reasons=result.extra_confirmation_reasons,
    )


def issue(db, uid, order, draft, result, expires, state):
    ticket = PREFIX + secrets.token_urlsafe(24)
    db.execute(
        "INSERT INTO amendments VALUES(?,?,?,?,?,?,?,?,?)",
        (digest(ticket), uid, order.order_id, order.revision, draft.model_dump_json(), basis(result), result.total, expires, state),
    )  # fmt: skip
    return ticket


def refused(db, uid, order_id, error):
    """The reason, beside the order that still stands."""
    row = db.execute("SELECT * FROM orders WHERE uid=? AND id=?", (uid, order_id)).fetchone()
    return Review(ok=False, error=error, order=row and commerce.revive(row))


def review(uid, order_id, revision, draft):
    """Check a draft and show what it would do. The order itself is not touched."""
    draft = draft.model_copy(deep=True)
    with transaction(True) as db:
        try:
            row = load(db, uid, order_id)
            must_be_open(row)
            if revision != row["revision"]:
                raise PolicyError("This order was changed somewhere else. Here is the latest version. Nothing was changed by you.")
            order, result = check(db, uid, row, draft)
            page = shown(order, result)
            if not page.lines:
                raise PolicyError("Nothing is different from the order you confirmed.")
        except PolicyError as e:
            return refused(db, uid, order_id, str(e))
        page.expires_at = min(time.time() + REVIEW_SECONDS, row["edit_until"])
        page.confirmation_id = issue(db, uid, order, draft, result, page.expires_at, "open")
        return page


def confirm(uid, order_id, ticket):
    """Save a reviewed change, or explain why the confirmed order stays as it is."""
    with transaction(True) as db:
        kept = db.execute(
            "SELECT * FROM amendments WHERE hash=? AND uid=? AND (order_id=? OR ?='')",
            (digest(ticket), uid, order_id, order_id),
        ).fetchone()
        if not kept:
            return refused(db, uid, order_id, "That change isn't open any more. Your order is unchanged.")
        order_id = kept["order_id"]
        try:
            return commit(db, uid, load(db, uid, order_id), kept)
        except PolicyError as e:
            return refused(db, uid, order_id, str(e))


def commit(db, uid, row, kept):
    if kept["state"] == "used":  # The same confirmation again, for example after a lost reply.
        order = commerce.revive(row)
        return Review(order=order, items=order.items, total=order.total, applied=True)
    if kept["state"] == "counted":
        raise PolicyError(f"That yes was already counted once. ₹{kept['total']} still needs a second, separate yes. Your order is unchanged.")
    must_be_open(row)
    if kept["state"] == "void":
        raise PolicyError("Those changes were discarded. Your order is unchanged.")
    if kept["revision"] != row["revision"]:
        raise PolicyError("This order was changed somewhere else first, so this change wasn't saved. Here is the latest version.")
    if time.time() >= kept["expires"]:
        raise PolicyError("That review expired. Your order is unchanged. Review the change again.")
    draft = Draft.model_validate_json(kept["draft"])
    order, result = check(db, uid, row, draft)
    if basis(result) != kept["basis"]:
        raise PolicyError("Prices or details changed after that review. Your order is unchanged. Review the change again.")
    page = shown(order, result)
    if result.needs_extra_confirmation and kept["state"] != "second":
        db.execute("UPDATE amendments SET state='counted' WHERE hash=?", (kept["hash"],))
        page.expires_at = kept["expires"]
        page.confirmation_id = issue(db, uid, order, draft, result, kept["expires"], "second")
        page.ok = False
        page.error = f"Not changed yet. ₹{result.total} is {' and '.join(result.extra_confirmation_reasons)}. Please confirm once more."
        return page
    new = order.model_copy(
        update={
            "items": result.items,
            "total": result.total,
            "eta": max(i.eta for i in result.items),
            "arrives_in": page.arrives_in,
            "kitchen_note": result.kitchen_note,
            "delivery_note": result.delivery_note,
            "revision": order.revision + 1,
            "changes": [*order.changes, Change(revision=order.revision + 1, at=time.time(), total=result.total, difference=page.difference)],
        }
    )  # fmt: skip
    saved = db.execute(
        "UPDATE orders SET payload=?,revision=? WHERE id=? AND uid=? AND revision=? AND cancelled=0 AND edit_until>?",
        (new.model_dump_json(), new.revision, row["id"], uid, order.revision, time.time()),
    )
    if not saved.rowcount:
        raise PolicyError(OVER)
    commerce.record(db, new, page.difference)
    db.execute("UPDATE amendments SET state='used' WHERE hash=?", (kept["hash"],))
    page.order, page.applied = new, True
    return page


def discard(uid, order_id=""):
    """The user said no. A delayed yes to an earlier review must not count."""
    with transaction(True) as db:
        db.execute(
            "UPDATE amendments SET state='void' WHERE uid=? AND (order_id=? OR ?='') AND state IN ('open','second')",
            (uid, order_id, order_id),
        )


def opened(uid, ticket):
    """(order, draft) behind an open review, so that chat can keep editing it. Or None."""
    with transaction() as db:
        kept = db.execute(
            "SELECT * FROM amendments WHERE hash=? AND uid=? AND state IN ('open','second')", (digest(ticket), uid)
        ).fetchone()
        if not kept:
            return None
        row = load(db, uid, kept["order_id"])
        return commerce.revive(row), Draft.model_validate_json(kept["draft"])
