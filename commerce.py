"""Carts, orders and tool dispatch, shared by both transports."""

import json
import os
import secrets
import time
from typing import Annotated, Literal

from pydantic import Field, ValidationError, validate_call

from domain import (
    NO_CAP,
    CartSummary,
    Diet,
    Order,
    Payment,
    PolicyError,
    Result,
    broken,
    check,
    dishes,
    item,
    later,
    menu,
    restaurants,
    search,
)
from lifecycle import STEP_SECONDS, STEPS, deadline, status  # noqa: F401  Part of this module's API.
from store import (
    MAX_CARTS,
    Cart,
    carts,
    digest,
    eater,
    recall,
    retain,
    transaction,
    user,
)

HIGH_VALUE = 2000
TICKET_SECONDS = 300
STRICT_BUDGET = os.getenv("STRICT_BUDGET", "0") == "1"


def snapshot(p, cart):
    lines = []
    for key, count, friend, line, note in cart.portions():
        eats = friend.eats(p) if friend else p
        check(eats, dishes[key])
        lines.append(item(dishes[key], eats, count, friend and friend.name, line, note))
    total = sum(i.quantity * i.price for i in lines)
    reasons = []
    if total > p.budget:
        if STRICT_BUDGET:
            raise PolicyError(f"₹{total} exceeds your ₹{p.budget} budget.")
        reasons.append(f"over your ₹{p.budget} budget")
    if total > HIGH_VALUE:
        reasons.append(f"above ₹{HIGH_VALUE:,}")
    return Result(
        items=lines,
        total=total,
        needs_extra_confirmation=bool(reasons),
        extra_confirmation_reasons=reasons,
        address=p.address,
        kitchen_note=cart.kitchen,
        cart=cart.number,
        people=cart.people,
    )


def with_delivery(db, uid, result):
    """The rider's note is kept with the user until one order takes it along."""
    result.delivery_note = recall(db, uid)[0].get("note", "")
    return result


def save(db, uid, cart):
    """Store one cart. Any open confirmation stops being valid."""
    write(db, uid, cart)
    revoke(db, uid)


def write(db, uid, cart):
    db.execute(
        "INSERT INTO carts VALUES(?,?,?,?,?) ON CONFLICT(uid,number) DO UPDATE SET "
        "lines=excluded.lines,people=excluded.people,limits=excluded.limits",
        (uid, cart.number, *map(json.dumps, (cart.lines, cart.people, cart.limits))),
    )
    notes = {k: m for k in cart.lines if (m := cart.marks(k))}
    if notes or cart.kitchen and cart.busy:
        db.execute(
            "INSERT OR REPLACE INTO cart_notes VALUES(?,?,?,?)",
            (uid, cart.number, json.dumps(notes), cart.kitchen),
        )
    else:
        db.execute("DELETE FROM cart_notes WHERE uid=? AND number=?", (uid, cart.number))


def basis(result):
    """What an approval covers. If any of it changes, the approval no longer counts."""
    lines = [[i.id, i.quantity, i.price, i.who or "", i.note] for i in result.items]
    notes = [result.kitchen_note, result.delivery_note]
    return json.dumps([sorted(lines), result.address, result.cart, notes])


def keep_ticket(db, uid, ticket, result):
    db.execute("DELETE FROM tickets WHERE uid=? AND expires<?", (uid, time.time() - 86400))
    db.execute(
        "INSERT INTO tickets VALUES(?,?,?,?,?,'open',NULL)",
        (digest(ticket), uid, basis(result), result.total, result.expires_at),
    )


def spend(db, ticket, state, order_id=None):
    db.execute(
        "UPDATE tickets SET state=?,order_id=? WHERE hash=?",
        (state, order_id, digest(ticket)),
    )


def refusal(db, uid, ticket):
    """Why a confirmation is not accepted. Another account's ticket looks like an unknown one."""
    if not ticket:
        return "Nothing was ordered. Review the cart first: call preview_order."
    row = db.execute(
        "SELECT * FROM tickets WHERE hash=? AND uid=?", (digest(ticket), uid)
    ).fetchone()
    if not row:
        return "This checkout is unavailable. Nothing was ordered. Preview the cart first."
    if row["state"] == "used":
        return f"That confirmation was already used for order {row['order_id']}. Nothing new was ordered."
    if row["state"] == "counted":
        return f"That yes was already counted once. ₹{row['total']} still needs a second, separate yes. Nothing was ordered."
    if time.time() >= row["expires"]:
        return "That preview expired. Nothing was ordered. Preview again and check the total."
    return "The cart or the delivery details changed after that preview. Nothing was ordered. Preview again and check the total."


def withdraw(uid):
    """The user said no. A delayed yes for the same preview must not count."""
    with transaction(True) as db:
        revoke(db, uid)


def revoke(db, uid):
    db.execute(
        "UPDATE users SET ticket=NULL,ticket_cart=NULL,expires=NULL,extra=0 WHERE id=?",
        (uid,),
    )


def finish(db, uid, number, state, order_id=None):
    """End a group order. Friends keep a read-only page that follows the order."""
    db.execute(
        "UPDATE groups SET state=?,order_id=? WHERE uid=? AND number=? AND state IN ('open','closed')",
        (state, order_id, uid, number),
    )


def activate(db, uid, number):
    db.execute("UPDATE users SET active=? WHERE id=?", (number, uid))


def home(cart):
    """The restaurant a cart belongs to."""
    if cart.group:
        return restaurants[cart.group.restaurant_id]
    key = next(iter(cart.lines), None)
    return restaurants[dishes[key]["restaurant_id"]] if key else None


def summaries(db, uid):
    """Every cart that holds something, plus the one in use."""
    active = db.execute("SELECT active FROM users WHERE id=?", (uid,)).fetchone()[0]
    found = carts(db, uid)
    found.setdefault(active, Cart(active))
    rows = []
    for number, cart in sorted(found.items()):
        if not cart.busy and number != active:
            continue
        p, r = eater(db, uid, cart), home(cart)
        row = CartSummary(
            number=number, active=number == active, people=cart.people,
            quantity=cart.count,
            total=sum(dishes[k]["price"] * n for k, n, _ in cart.servings()),
        )  # fmt: skip
        if r:
            row.restaurant_id, row.restaurant, row.city = r["id"], r["name"], r["city"]
            row.arrives_in = max(
                (item(dishes[k], p).arrives_in for k, _, _ in cart.servings()), default=0
            )
            try:
                snapshot(p, cart)
            except PolicyError as e:
                row.problem = str(e)
        rows.append(row)
    return rows


def free_number(found):
    """The lowest cart number with nothing in it."""
    used = {n for n, c in found.items() if c.busy}
    for n in range(1, MAX_CARTS + 1):
        if n not in used:
            return n
    raise PolicyError(f"You already have {MAX_CARTS} carts. Order or clear one first.")


def cart_for(uid, restaurant_id):
    """The cart a dish from this restaurant belongs in, for the people now being served."""
    with transaction() as db:
        return number_for(db, uid, restaurant_id)


def number_for(db, uid, restaurant_id):
    cart = user(db, uid)[2]
    if not cart.busy or home(cart)["id"] == restaurant_id:
        return cart.number
    found = carts(db, uid)
    for n, c in found.items():
        if c.busy and home(c)["id"] == restaurant_id and c.people == cart.people:
            return n
    return free_number(found)


Qty = Annotated[int, Field(ge=1, le=99)]
CartNumber = Annotated[int, Field(ge=0, le=MAX_CARTS)]
Action = Literal["add", "set", "remove", "replace", "clear"]
Sort = Literal["rating", "price", "eta"]


def known_cart(db, uid, number):
    """Refuse a cart number the user does not have. 0 is always the cart in use."""
    if number:
        active = db.execute("SELECT active FROM users WHERE id=?", (uid,)).fetchone()[0]
        cart = carts(db, uid).get(number)
        if number != active and not (cart and cart.busy):
            raise PolicyError(f"There is no cart {number}.")


@validate_call
def add_to_cart(
    uid: int,
    dish_id: str,
    quantity: Qty = 1,
    action: Action = "add",
    replace_id: str = "",
    max_total: int | None = None,
    exclude: list[str] = [],
    cart: CartNumber = 0,
) -> Result:
    with transaction(True) as db:
        if action != "add":
            known_cart(db, uid, cart)
        current = user(db, uid)[2]
        _, p, basket = user(db, uid, cart)
        if not basket.busy and basket.number != current.number:
            # A new cart is for the same people, with the same limits, until told otherwise.
            basket = Cart(basket.number, people=current.people, limits=current.limits)
            p = eater(db, uid, basket)
        lines = basket.lines
        before = sum(dishes[k]["price"] * n for k, n, _ in basket.servings())
        if action == "clear":
            finish(db, uid, basket.number, "ended")
            basket = Cart(basket.number)
            lines, p = basket.lines, eater(db, uid, basket)
        elif action == "remove":
            if dish_id not in lines:
                raise PolicyError("Dish is not in the cart.")
            del lines[dish_id]
        else:
            if dish_id not in dishes:
                raise PolicyError("Unknown dish.")
            check(p, dishes[dish_id])
            if action == "replace":
                if replace_id not in lines:
                    raise PolicyError("Select an existing dish to swap.")
                del lines[replace_id]
            place = home(basket)
            if place and place["id"] != dishes[dish_id]["restaurant_id"]:
                raise PolicyError(
                    f"Cart {basket.number} is from {place['name']}. Clear the cart before "
                    "changing restaurants, or add this to another cart number."
                )
            marks = basket.marks(dish_id)
            if action == "set" and len(marks) == 1 and marks[0]["quantity"] == lines.get(dish_id):
                # "Make it two" of a dish with one note means two of the same.
                basket.notes[dish_id] = [{**marks[0], "quantity": quantity}]
            lines[dish_id] = quantity + (
                lines.get(dish_id, 0) if action == "add" else 0
            )
            if lines[dish_id] > 99:
                raise PolicyError("Maximum 99 per dish.")
        result = snapshot(p, basket)
        # Limits stated in the conversation cover the whole cart, not only the new line, and are
        # kept with it. Making a cart smaller is always allowed.
        if action not in ("remove", "clear"):
            stored = basket.limits
            cap = max_total if max_total is not None else stored.get("max_price")
            if cap is not None and cap < NO_CAP and result.total > max(cap, 0):
                if result.total >= before:
                    raise PolicyError(
                        f"That makes the cart ₹{result.total}, over your requested budget of ₹{cap}. Cart unchanged."
                    )
            rules = {"exclude": [*exclude, *stored.get("exclude", [])], "diet": stored.get("diet")}  # fmt: skip
            if issue := broken(rules, result.items, 0):
                raise PolicyError(issue + " Cart unchanged.")
        save(db, uid, basket)
        activate(db, uid, basket.number)
        result.carts = summaries(db, uid)
        return with_delivery(db, uid, result)


@validate_call
def view_cart(uid: int, cart: CartNumber = 0) -> Result:
    with transaction() as db:
        known_cart(db, uid, cart)
        _, p, basket = user(db, uid, cart)
        result = with_delivery(db, uid, snapshot(p, basket))
        result.carts = summaries(db, uid)
        return result


@validate_call
def preview_order(uid: int, cart: CartNumber = 0) -> Result:
    with transaction(True) as db:
        known_cart(db, uid, cart)
        _, p, basket = user(db, uid, cart)
        if not basket.count:
            raise PolicyError("Your cart is empty.")
        result = with_delivery(db, uid, snapshot(p, basket))
        if issue := broken(basket.limits, result.items, result.total):
            raise PolicyError(issue)
        result.confirmation_id = secrets.token_urlsafe(24)
        result.expires_at = time.time() + TICKET_SECONDS
        result.warnings = later(basket.limits, result.items)
        keep_ticket(db, uid, result.confirmation_id, result)
        db.execute(
            "UPDATE users SET ticket=?,ticket_cart=?,active=?,expires=?,extra=0 WHERE id=?",
            (
                result.confirmation_id,
                basket.number,
                basket.number,
                result.expires_at,
                uid,
            ),
        )
        return result


@validate_call
def place_order(
    uid: int, confirmation_id: str, payment_method: Payment = "cod"
) -> Result:
    """Orders exactly the cart that was previewed. Payment is recorded, never taken."""
    with transaction(True) as db:
        u = user(db, uid)[0]
        if (
            not confirmation_id
            or confirmation_id != u["ticket"]
            or time.time() >= u["expires"]
        ):
            raise PolicyError(refusal(db, uid, confirmation_id))
        _, p, basket = user(db, uid, u["ticket_cart"])
        if not basket.count:
            raise PolicyError("Your cart is empty. Nothing was ordered.")
        result = with_delivery(db, uid, snapshot(p, basket))
        if issue := broken(basket.limits, result.items, result.total):
            raise PolicyError(issue)
        shown = db.execute(
            "SELECT basis,total FROM tickets WHERE hash=?", (digest(confirmation_id),)
        ).fetchone()
        if not shown or shown["basis"] != basis(result):
            was = f"from ₹{shown['total']} to ₹{result.total}" if shown else ""
            changed = "total changed " + was if was and shown["total"] != result.total else "order changed"  # fmt: skip
            raise PolicyError(
                f"The {changed.strip()} after that preview. Nothing was ordered. Preview again and ask for a new yes."
            )
        if result.needs_extra_confirmation and not u["extra"]:
            # Consume the first approval. Its retry cannot stand in for a second yes.
            result.confirmation_id = secrets.token_urlsafe(24)
            spend(db, confirmation_id, "counted")
            result.expires_at = u["expires"]
            keep_ticket(db, uid, result.confirmation_id, result)
            db.execute(
                "UPDATE users SET extra=1, ticket=? WHERE id=?",
                (result.confirmation_id, uid),
            )
            result.ok = False
            result.error = (
                f"NOT PLACED. ₹{result.total} is "
                + " and ".join(result.extra_confirmation_reasons)
                + ". Ask the user to confirm again, then call place_order with the new confirmation_id."
            )
            return result
        prefs = recall(db, uid)[0]
        placed = time.time()
        order = Order(
            order_id=secrets.token_hex(8),
            status="PLACED",
            items=result.items,
            total=result.total,
            address=p.address,
            eta=max(i.eta for i in result.items),
            cart=basket.number,
            people=basket.people,
            payment_method=payment_method,
            kitchen_note=result.kitchen_note,
            delivery_note=prefs.pop("note", ""),
            placed_at=placed,
            arrives_in=max(i.arrives_in for i in result.items),
            edit_until=deadline(placed),
        )
        # What a later change is checked against: the stated limits and the delivery point.
        terms = {"limits": basket.limits, "point": p.model_dump(include={"city", "address", "lat", "lng"})}
        db.execute(
            "INSERT INTO orders(id,uid,placed,payload,edit_until,terms) VALUES(?,?,?,?,?,?)",
            (order.order_id, uid, placed, order.model_dump_json(), order.edit_until, json.dumps(terms)),
        )
        record(db, order, 0)
        spend(db, confirmation_id, "used", order.order_id)
        retain(db, uid, prefs=prefs)  # A delivery note belongs to one order.
        save(db, uid, Cart(basket.number))
        finish(db, uid, basket.number, "placed", order.order_id)
        waiting = [c for c in summaries(db, uid) if c.quantity and not c.problem]
        if waiting:
            activate(db, uid, waiting[0].number)
        return Result(order=order, carts=waiting)


def record(db, order, difference):
    """Keep every confirmed version of an order. These rows are never changed."""
    db.execute(
        "INSERT INTO order_history VALUES(?,?,?,?,?)",
        (order.order_id, order.revision, time.time(), order.model_dump_json(), difference),
    )


def revive(row):
    """A stored order with its current status."""
    order = Order.model_validate_json(row["payload"])
    order.status, order.placed_at = status(row), row["placed"]
    order.edit_until, order.revision = row["edit_until"], row["revision"]
    order.arrives_in = order.arrives_in or order.eta  # Older orders had no change window.
    return order


def orders(uid, limit=20):
    """Recent orders, newest first, with their current status."""
    with transaction() as db:
        rows = db.execute(
            "SELECT * FROM orders WHERE uid=? ORDER BY placed DESC LIMIT ?",
            (uid, limit),
        ).fetchall()
    found = []
    for row in rows:
        found.append(revive(row))
    return found


def order_in(db, uid, order_id):
    row = db.execute(
        "SELECT * FROM orders WHERE uid=? AND id=?", (uid, order_id)
    ).fetchone()
    return revive(row)


def lookup(uid, order_id="", cancel=False):
    with transaction(cancel) as db:
        row = db.execute(
            "SELECT * FROM orders WHERE uid=? AND (id=? OR ?='') ORDER BY placed DESC LIMIT 1",
            (uid, order_id, order_id),
        ).fetchone()
        if not row:
            raise PolicyError("Order not found.")
        order = revive(row)
        if cancel:
            if not order_id or order.status not in STEPS[:2]:
                state = order.status.replace("_", " ").lower()
                raise PolicyError(f"Cannot cancel this order. It is {state}.")
            db.execute(
                "UPDATE orders SET cancelled=1 WHERE uid=? AND id=?", (uid, order_id)
            )
            order.status = "CANCELLED"
        return Result(order=order)


@validate_call
def search_restaurants(
    uid: int,
    query: str = "",
    cuisine: str = "",
    restaurant_id: str = "",
    max_price: int = 100000,
    min_rating: float = 0,
    max_eta: int = 10000,
    min_spice: int = 0,
    max_spice: int = 5,
    diet: Diet | None = None,
    exclude: list[str] = [],
    limit: Annotated[int, Field(ge=1, le=500)] = 12,
    restaurant_name: str = "",
    offset: Annotated[int, Field(ge=0)] = 0,
    sort: Sort = "rating",
    veg_only: bool = False,
) -> Result:
    params = locals().copy()
    del params["uid"]
    with transaction() as db:
        _, p, _ = user(db, uid)
    return search(p, **params)


def execute(uid, name, **args):
    try:
        match name:
            case "search_restaurants":
                return search_restaurants(uid, **args)
            case "get_menu":
                with transaction() as db:
                    return menu(user(db, uid)[1], args["restaurant_id"])
            case "add_to_cart":
                return add_to_cart(uid, **args)
            case "view_cart":
                return view_cart(uid, **args)
            case "preview_order":
                return preview_order(uid, **args)
            case "place_order":
                return place_order(uid, **args)
            case "track_order" | "cancel_order":
                return lookup(uid, args.get("order_id", ""), name == "cancel_order")
            case _:
                raise PolicyError("Unknown tool.")
    except PolicyError as e:
        return Result(ok=False, error=str(e))
    except (TypeError, KeyError, ValidationError):
        return Result(ok=False, error="Invalid tool arguments.")
