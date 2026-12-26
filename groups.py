"""Group orders. Friends open a link and add their own dishes to the host's cart.

The link lets someone join one cart and nothing else. Each friend gets a separate token that
works only on their own dishes. A friend can never preview, pay, cancel or see the address.
"""

import json
import secrets
import sqlite3
import time
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, field_validator

import commerce
import store
from domain import (
    NO_CAP,
    Diet,
    PolicyError,
    Profile,
    allowed,
    check,
    dishes,
    item,
    place,
    restaurants,
)
from store import Cart, transaction

HOURS = 24
MAX_FRIENDS = 10
MAX_PORTIONS = 20
RESERVED = {"me", "you", "host", "guest", "genie"}

Name = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=30, pattern=r"^[^\W\d_][\w' .-]*$"
    ),
]  # fmt: skip


class Stranger(PolicyError):
    """The token does not belong to anyone in this group."""


class Eats(BaseModel):
    diet: Diet
    allergens: list[str] = Field([], max_length=20)

    @field_validator("allergens")
    @classmethod
    def known(cls, v):
        return Profile(city="Delhi", diet="veg", allergens=v).allergens


class Guest(Eats):
    name: Name


class Choice(BaseModel):
    dish_id: str = Field(max_length=20)
    quantity: int = Field(ge=0, le=MAX_PORTIONS)


# Host


def start(uid, restaurant_id, host):
    if restaurant_id not in restaurants:
        raise PolicyError("Unknown restaurant.")
    if host.lower() in RESERVED:
        raise PolicyError("Use your own name, so friends know whose order it is.")
    with transaction(True) as db:
        r, p = restaurants[restaurant_id], store.profile(db, uid)
        if not r["is_open"]:
            raise PolicyError(f"{r['name']} is closed and cannot take orders.")
        if r["city"] != p.city:
            raise PolicyError(f"{r['name']} does not deliver to {p.city}.")
        current = store.user(db, uid)[2]
        number = commerce.number_for(db, uid, restaurant_id)
        cart = store.carts(db, uid).get(number)
        if not (cart and cart.group):
            if not (cart and cart.busy):
                cart = Cart(number, people=current.people, limits=current.limits)
                commerce.write(db, uid, cart)
            code = secrets.token_urlsafe(16)
            db.execute(
                "INSERT INTO groups(code,uid,number,restaurant_id,host,expires,state) VALUES(?,?,?,?,?,?,'open')",
                (code, uid, number, restaurant_id, host, time.time() + HOURS * 3600),
            )
        commerce.activate(db, uid, number)
        return {"number": number, "code": store.carts(db, uid)[number].group.code}


def shared(db, uid, number):
    cart = store.carts(db, uid).get(number)
    if not cart or not cart.group:
        raise PolicyError(f"Cart {number} is not a group order.")
    return cart


def gate(uid, number, is_open):
    """Stop or allow changes by friends. Their dishes stay either way."""
    with transaction(True) as db:
        db.execute(
            "UPDATE groups SET state=?,expires=? WHERE code=?",
            (
                "open" if is_open else "closed",
                time.time() + HOURS * 3600,
                shared(db, uid, number).group.code,
            ),
        )


def end(uid, number):
    """Back to an ordinary cart with only the host's own dishes."""
    with transaction(True) as db:
        shared(db, uid, number)
        commerce.finish(db, uid, number, "ended")
        withdraw(db, uid, number)


def remove(uid, number, friend):
    with transaction(True) as db:
        code = shared(db, uid, number).group.code
        db.execute("DELETE FROM friends WHERE id=? AND code=?", (friend, code))
        withdraw(db, uid, number)


def withdraw(db, uid, number):
    """The cart changed, so a preview of it is no longer what the host would be paying for."""
    db.execute(
        "UPDATE users SET ticket=NULL,ticket_cart=NULL,expires=NULL,extra=0 WHERE id=? AND ticket_cart=?",
        (uid, number),
    )


# Dishes the host arranges for people who have not opened a link


class Seat(BaseModel):
    """One diner at a table the host fills, checked against that diner's own rules."""

    name: Name
    diet: Diet
    allergens: list[str] = []
    dish_id: str
    quantity: int = Field(1, ge=1, le=MAX_PORTIONS)


def table(db, uid, cart, restaurant_id):
    """The group behind a cart, made without a public link when there is none."""
    if not cart.group:
        commerce.write(db, uid, cart)
        db.execute(
            "INSERT INTO groups(code,uid,number,restaurant_id,host,expires,state) VALUES(?,?,?,?,'You',?,'closed')",
            (secrets.token_urlsafe(16), uid, cart.number, restaurant_id, time.time() + HOURS * 3600),
        )  # fmt: skip
    return store.carts(db, uid)[cart.number].group.code


def sit(db, code, seat):
    """Add a diner, or add a dish to one who is already there."""
    old = next((f for f in store.friends(db, code) if f.name.lower() == seat.name.lower()), None)
    if old:
        old.diet, old.allergens = seat.diet, seat.allergens
        old.lines[seat.dish_id] = old.lines.get(seat.dish_id, 0) + seat.quantity
        return keep(db, old)
    db.execute(
        "INSERT INTO friends(code,hash,name,diet,allergens,lines) VALUES(?,?,?,?,?,?)",
        (
            code,
            store.digest(secrets.token_urlsafe(32)),  # Nobody holds this token.
            seat.name,
            seat.diet,
            json.dumps(seat.allergens),
            json.dumps({seat.dish_id: seat.quantity}),
        ),
    )


def settle(db, uid, number):
    """Check the finished cart as a whole. An exception undoes every change."""
    cart = store.carts(db, uid)[number]
    result = commerce.snapshot(store.eater(db, uid, cart), cart)
    if issue := commerce.broken(cart.limits, result.items, result.total):
        raise PolicyError(issue + " Cart unchanged.")
    commerce.activate(db, uid, number)
    commerce.revoke(db, uid)
    return result


def seat_all(uid, restaurant_id, mine, seats, limits):
    """Put a whole meal plan in one new cart, or nothing at all."""
    with transaction(True) as db:
        me = store.user(db, uid)[2]
        number = me.number if not me.busy else commerce.free_number(store.carts(db, uid))
        cart = Cart(number, dict(mine), [], limits)
        code = table(db, uid, cart, restaurant_id)
        for s in seats:
            sit(db, code, s)
        return settle(db, uid, number)


def hand_over(uid, dish_id, quantity, seat):
    """Part of the host's line becomes someone else's dish. The rest stays the host's."""
    with transaction(True) as db:
        cart = store.user(db, uid)[2]
        if cart.lines.get(dish_id, 0) < quantity:
            raise PolicyError("That many portions are not in the cart.")
        place = dishes[dish_id]["restaurant_id"]
        if dishes[seat.dish_id]["restaurant_id"] != place:
            raise PolicyError("That dish is from another restaurant.")
        cart.lines[dish_id] -= quantity
        if not cart.lines[dish_id]:
            del cart.lines[dish_id]
        commerce.write(db, uid, cart)
        sit(db, table(db, uid, cart, place), seat)
        return settle(db, uid, cart.number)


# Splitting the bill


def share(uid, number, dish_id, on):
    """Mark one of the host's dishes as shared by everyone, if everyone can eat it."""
    with transaction(True) as db:
        cart = shared(db, uid, number)
        g = cart.group
        if dish_id not in cart.lines:
            raise PolicyError("Only your own dishes can be shared.")
        if on and any(not allowed(dishes[dish_id], f.diet, f.allergens) for f in g.friends):
            raise PolicyError("That dish doesn't suit everyone in this order, so it can't be shared.")  # fmt: skip
        ids = [k for k in g.shared if k != dish_id] + [dish_id] * bool(on)
        db.execute("UPDATE groups SET shared=? WHERE code=?", (json.dumps(ids), g.code))


def split(cart):
    """What each person owes in paise: their own dishes plus an equal part of shared ones.

    Shares always add up to the total. Paise that do not divide go to the first people in
    the list, one each. Someone who can't eat a shared dish leaves it with the host.
    """
    g = cart.group
    owed = {None: 0} | {f.id: 0 for f in g.friends}
    for key, n, friend in cart.servings():
        cost = dishes[key]["price"] * n * 100
        if friend or key not in g.shared or not all(
            allowed(dishes[key], f.diet, f.allergens) for f in g.friends
        ):  # fmt: skip
            owed[friend and friend.id] += cost
            continue
        part, extra = divmod(cost, len(owed))
        for k, who in enumerate(owed):
            owed[who] += part + (k < extra)
    return owed


def shown(cart, p):
    """What the host sees: who joined, the rules they are checked against and their dishes."""
    g, owed = cart.group, split(cart)
    return {
        "code": g.code,
        "open": g.open,
        "link": g.host != "You",  # A table the host filled alone has no link to share.
        "shared": g.shared,
        "you_owe": owed[None] / 100,
        "friends": [
            {
                "id": f.id,
                "name": f.name,
                "diet": f.diet,
                "allergens": f.allergens,
                "items": basket(f, p),
                "owes": owed[f.id] / 100,
            }
            for f in g.friends
        ],
    }


def basket(friend, p):
    eats = friend.eats(p)
    return [item(dishes[k], eats, n).model_dump() for k, n in friend.lines.items()]


# Friends


def find(db, code):
    row = db.execute("SELECT * FROM groups WHERE code=?", (code,)).fetchone()
    if not row:
        raise PolicyError("This link doesn't work. Ask your friend for a new one.")
    return row


def member(db, code, token):
    """The group row and the friend this token belongs to."""
    row = find(db, code)
    found = db.execute(
        "SELECT id FROM friends WHERE code=? AND hash=?", (code, store.digest(token))
    ).fetchone()
    if not found:
        raise Stranger("Join this order first.")
    return row, next(f for f in store.friends(db, code) if f.id == found["id"])


def state(row):
    if row["state"] == "open" and time.time() >= row["expires"]:
        return "closed"
    return row["state"]


def must_be_open(row):
    if state(row) != "open":
        reason = {
            "placed": "This order has been placed.",
            "ended": f"{row['host']} ended this group order.",
        }.get(row["state"], f"{row['host']} is not taking more changes.")
        raise PolicyError(reason + " Your dishes were not changed.")


def invitation(code):
    """What the link shows before joining. No address, no dishes and no other names."""
    with transaction() as db:
        row = find(db, code)
    r = restaurants[row["restaurant_id"]]
    return {
        "host": row["host"],
        "restaurant": r["name"],
        "cuisine": r["cuisine"],
        "city": r["city"],
        "state": state(row),
    }


def join(code, guest):
    token = secrets.token_urlsafe(32)
    with transaction(True) as db:
        row = find(db, code)
        must_be_open(row)
        taken = {f.name.casefold() for f in store.friends(db, code)}
        if len(taken) >= MAX_FRIENDS:
            raise PolicyError(f"This order already has {MAX_FRIENDS} friends.")
        name = guest.name.casefold()
        if name in taken | RESERVED | {row["host"].casefold()}:
            raise PolicyError(f"{guest.name} is already used here. Add an initial.")
        try:
            db.execute(
                "INSERT INTO friends(code,hash,name,diet,allergens,lines) VALUES(?,?,?,?,?,'{}')",
                (
                    code,
                    store.digest(token),
                    guest.name,
                    guest.diet,
                    json.dumps(guest.allergens),
                ),
            )
        except sqlite3.IntegrityError:
            raise PolicyError(f"{guest.name} is already used here. Add an initial.")
    return {"token": token}


def view(code, token):
    with transaction() as db:
        return show(db, *member(db, code, token))


def show(db, row, me):
    """One friend's page: their menu, their dishes, and what everyone else is having."""
    uid = row["uid"]
    live = row["state"] in ("open", "closed")
    r = restaurants[row["restaurant_id"]]
    page = {
        "host": row["host"],
        "restaurant": r["name"],
        "cuisine": r["cuisine"],
        "state": state(row),
        "me": {"name": me.name, "diet": me.diet, "allergens": me.allergens},
        "mine": [],
        "others": [],
        "menu": [],
        "hidden": 0,
        "note": "",
        "left": None,
        "split": [],
        "order": None,
    }
    if row["order_id"]:
        # The order is the record of what was bought. Nothing of the host's address is shown.
        order = commerce.order_in(db, uid, row["order_id"])
        page["order"] = {"status": order.status, "eta": order.eta, "arrives_in": order.arrives_in}
        served = [(i.who or row["host"], i.model_dump()) for i in order.items]
    elif live:
        cart = store.carts(db, uid)[row["number"]]
        p = store.eater(db, uid, cart)
        served = [
            (f.name if f else row["host"], item(dishes[k], p, n).model_dump())
            for k, n, f in cart.servings()
        ]
        page["share"] = split(cart)[me.id] / 100
        eats, avoid = me.eats(p), cart.limits.get("exclude", [])
        here = [d for d in dishes.values() if d["restaurant_id"] == r["id"]]
        fits = [
            d
            for d in here
            if allowed(d, me.diet, me.allergens) and allowed(d, "nonveg", avoid)
        ]
        page["menu"] = [item(d, eats).model_dump() for d in fits]
        page["hidden"] = len(here) - len(fits)
        if not place(p, r).deliverable:
            page["note"] = f"{row['host']}'s order is on hold, so nothing can be added now."
        elif avoid:
            page["note"] = f"{row['host']} asked for no {', '.join(avoid).replace('_', ' ')} in this order."  # fmt: skip
        page["split"] = [dishes[k]["name"] for k in cart.group.shared if k in cart.lines]
        cap = cart.limits.get("max_price", NO_CAP)
        if cap < NO_CAP:
            spent = sum(i["price"] * i["quantity"] for _, i in served)
            page["left"] = max(0, cap - spent)
    else:
        served = []
    for name, i in served:
        if name == me.name:
            page["mine"].append(i)
        else:
            page["others"].append({"name": name, "dish": i["name"], "quantity": i["quantity"]})  # fmt: skip
    return page


def choose(code, token, choice):
    """Set how many of a dish this friend wants. 0 takes it out."""
    with transaction(True) as db:
        row, me = member(db, code, token)
        must_be_open(row)
        uid, number, host = row["uid"], row["number"], row["host"]
        cart = store.carts(db, uid)[number]
        p = store.eater(db, uid, cart)
        had = me.lines.get(choice.dish_id, 0)
        if choice.quantity > had:
            dish = dishes.get(choice.dish_id)
            if not dish or dish["restaurant_id"] != row["restaurant_id"]:
                raise PolicyError("That dish is not on this menu.")
            r = restaurants[row["restaurant_id"]]
            if not place(p, r).deliverable:
                raise PolicyError(f"{host}'s order is on hold. Nothing was added.")
            if not allowed(dish, me.diet, me.allergens):
                raise PolicyError("That dish doesn't suit your diet or allergies." + instead(me, cart))
            check(me.eats(p), dish)
            if not allowed(dish, "nonveg", cart.limits.get("exclude", [])):
                raise PolicyError(f"{dish['name']} contains something {host} asked to keep out of this order.")  # fmt: skip
            total = sum(dishes[k]["price"] * n for k, n, _ in cart.servings())
            total += (choice.quantity - had) * dish["price"]
            if total > cart.limits.get("max_price", NO_CAP):
                raise PolicyError(f"That goes over the ₹{cart.limits['max_price']} limit {host} set for the whole order. Nothing was added.")  # fmt: skip
            if commerce.STRICT_BUDGET and total > p.budget:
                raise PolicyError(f"That goes over {host}'s budget. Nothing was added.")
        if choice.quantity:
            me.lines[choice.dish_id] = choice.quantity
        else:
            me.lines.pop(choice.dish_id, None)
        if choice.quantity != had:
            keep(db, me)
            withdraw(db, uid, number)
        return show(db, row, me)


def instead(me, cart):
    """Another dish on this menu that this friend can have."""
    avoid = cart.limits.get("exclude", [])
    fits = [
        d
        for d in dishes.values()
        if d["restaurant_id"] == cart.group.restaurant_id
        and allowed(d, me.diet, me.allergens)
        and allowed(d, "nonveg", avoid)
    ]
    best = max(fits, key=lambda d: (d["rating"], d["id"]), default=None)
    return f" Try {best['name']} for ₹{best['price']}?" if best else ""


def update(code, token, eats):
    """Change a friend's own diet or allergies. Dishes that no longer suit them go."""
    with transaction(True) as db:
        row, me = member(db, code, token)
        must_be_open(row)
        me.diet, me.allergens = eats.diet, eats.allergens
        bad = [k for k in me.lines if not allowed(dishes[k], me.diet, me.allergens)]
        for k in bad:
            del me.lines[k]
        keep(db, me)
        if bad:
            withdraw(db, row["uid"], row["number"])
        return {**show(db, row, me), "removed": [dishes[k]["name"] for k in bad]}


def keep(db, me):
    db.execute(
        "UPDATE friends SET diet=?,allergens=?,lines=? WHERE id=?",
        (me.diet, json.dumps(me.allergens), json.dumps(me.lines), me.id),
    )
