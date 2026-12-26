"""What Genie remembers about one user: profile, people, places, stated limits and tastes.

Only the user's own words or clicks reach these methods. No MCP tool or model can call them,
so a model cannot loosen a diet or switch to a person with fewer allergies.
"""

import json
import re
import time
from collections import Counter
from typing import Literal

from pydantic import BaseModel, Field, field_validator

import amendments
import commerce
import groups
import places
import store
from domain import Diet, PolicyError, Profile, allowed, cities, dishes
from store import Cart, transaction

ME = "me"
GUEST = "Guest"  # Someone unnamed. Asked about every time, never remembered.
MAX_PEOPLE = 20
REMEMBER = 2 * 3600  # How long the thread of a conversation lasts.
STALE_DAYS = 60  # Older orders are not brought up unless the user asks.


class Person(BaseModel):
    name: str = Field(min_length=1, max_length=30, pattern=r"^[^\W\d_][\w' .-]*$")
    diet: Diet | Literal[""]  # Empty until the user says it. Ordering for them asks.
    allergens: list[str] = []

    @field_validator("allergens")
    @classmethod
    def known(cls, v):
        return Profile(city="Delhi", diet="veg", allergens=v).allergens


class Place(BaseModel):
    """A delivery point from the picker, the device or a chat message."""

    label: str = Field("", max_length=30)
    city: str = ""
    area: str = Field("", max_length=60)
    address: str = Field("", max_length=250)
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)


class Account:
    def __init__(self, uid):
        self.uid = uid

    # Profile and people

    def profile(self):
        with transaction() as db:
            return store.profile(db, self.uid)

    def eater(self):
        """The profile governing the cart in use."""
        with transaction() as db:
            return store.user(db, self.uid)[1]

    def people(self):
        with transaction() as db:
            return store.people(db, self.uid)

    def save_profile(self, data):
        with transaction(True) as db:
            return self._store_profile(db, data)

    def _store_profile(self, db, p):
        db.execute(
            "UPDATE users SET profile=? WHERE id=?", (p.model_dump_json(), self.uid)
        )
        return self._settle(db)

    def _settle(self, db, refocus=False):
        """After any change to who, what or where: drop unsuitable dishes, revoke confirmations,
        and leave a cart that can't be delivered. Carts for another city are kept, not emptied.
        refocus also leaves an empty cart when another one has food in it.

        Returns the names of removed dishes.
        """
        removed = []
        found = store.carts(db, self.uid)
        for cart in found.values():
            p = store.eater(db, self.uid, cart)
            bad = [k for k in cart.lines if not allowed(dishes[k], p.diet, p.allergens)]
            for k in bad:
                removed.append(dishes[k]["name"])
                del cart.lines[k]
            if bad:
                commerce.save(db, self.uid, cart)
        commerce.revoke(db, self.uid)
        rows = commerce.summaries(db, self.uid)
        now = next(r for r in rows if r.active)
        if now.problem or refocus and not now.quantity:
            ready = [r.number for r in rows if r.quantity and not r.problem]
            if ready:
                commerce.activate(db, self.uid, ready[0])
            elif now.problem:
                free = commerce.free_number(store.carts(db, self.uid))
                commerce.activate(db, self.uid, free)
        return removed

    def add_allergies(self, found):
        with transaction(True) as db:
            p = store.profile(db, self.uid)
            p.allergens = sorted({*p.allergens, *found})
            return self._store_profile(db, p)

    # What was said, as opposed to who someone is

    def prefs(self):
        """Wishes the user stated: quiet, plain, spice, lang and orders that were not theirs."""
        with transaction() as db:
            return store.recall(db, self.uid)[0]

    def wish(self, **changes):
        """Change stated wishes. None removes one."""
        with transaction(True) as db:
            prefs = {**store.recall(db, self.uid)[0], **changes}
            prefs = {k: v for k, v in prefs.items() if v not in (None, "", [], False)}
            store.retain(db, self.uid, prefs=prefs)
            return prefs

    def state(self):
        """What the last few turns were about. It grants nothing: tools check every write."""
        with transaction() as db:
            state = store.recall(db, self.uid)[1]
        if time.time() - state.get("at", 0) > REMEMBER:
            return {}
        return state

    def keep_state(self, state):
        with transaction(True) as db:
            store.retain(db, self.uid, state={**state, "at": time.time()})

    def settle_guess(self, **known):
        """A guest answered something that was only a default until now."""
        p = self.profile()
        left = [k for k in p.unsure if k not in known]
        return self.save_profile(p.model_copy(update={**known, "unsure": left}))

    def withdraw(self):
        """Nothing that is waiting for a yes may be approved any more."""
        commerce.withdraw(self.uid)
        amendments.discard(self.uid)

    def save_person(self, name, diet=None, allergens=(), replace=False):
        """Remember someone. Facts from chat add up; the memory panel replaces them."""
        with transaction(True) as db:
            known = store.people(db, self.uid)
            old = next((v for k, v in known.items() if k.lower() == name.lower()), None)
            if not old and len(known) >= MAX_PEOPLE:
                raise PolicyError(f"I can remember up to {MAX_PEOPLE} people.")
            if old and not replace and name != GUEST:
                diet = diet or old["diet"]
                allergens = {*old["allergens"], *allergens}
            person = Person(
                name=name,
                diet=diet or "",
                allergens=sorted(allergens),
            )
            db.execute(
                "INSERT INTO people VALUES(?,?,?,?) ON CONFLICT(uid,name) DO UPDATE SET "
                "diet=excluded.diet,allergens=excluded.allergens",
                (self.uid, name, person.diet, json.dumps(person.allergens)),
            )
            return person, self._settle(db)

    def forget_person(self, name):
        """Their carts fall back to the account holder's own profile."""
        with transaction(True) as db:
            db.execute("DELETE FROM people WHERE uid=? AND name=?", (self.uid, name))
            for cart in store.carts(db, self.uid).values():
                kept = [n for n in cart.people if n.lower() != name.lower()]
                if kept != cart.people:
                    cart.people = [] if kept == [ME] else kept
                    commerce.save(db, self.uid, cart)
            return self._settle(db)

    # Carts and orders

    def cart_for(self, restaurant_id):
        return commerce.cart_for(self.uid, restaurant_id)

    def orders(self):
        return commerce.orders(self.uid)

    def serving(self):
        """Who the cart in use is for. An empty list is the account holder."""
        with transaction() as db:
            return store.user(db, self.uid)[2].people

    def holding(self):
        """Is there food in the cart in use?"""
        with transaction() as db:
            return bool(store.user(db, self.uid)[2].count)

    def sharing(self):
        """Is the cart in use a group order?"""
        with transaction() as db:
            return bool(store.user(db, self.uid)[2].group)

    def refocus(self):
        """Move on to a cart that has food in it, if the one in use is empty."""
        with transaction(True) as db:
            if not store.user(db, self.uid)[2].count:
                self._settle(db, refocus=True)

    def carts(self):
        """Every open cart with its dishes, for the cart panel."""
        with transaction() as db:
            found = store.carts(db, self.uid)
            rows = []
            for row in commerce.summaries(db, self.uid):
                cart = found.get(row.number) or Cart(row.number)
                p = store.eater(db, self.uid, cart)
                items = [
                    commerce.item(dishes[k], p, n, line=line, note=note)
                    for k, n, friend, line, note in cart.portions()
                    if not friend
                ]
                rows.append(
                    {
                        **row.model_dump(),
                        "items": [i.model_dump() for i in items],
                        "limits": cart.limits,
                        "kitchen_note": cart.kitchen,
                        "group": groups.shown(cart, p) if cart.group else None,
                    }
                )
            return rows

    def use(self, number):
        with transaction(True) as db:
            commerce.known_cart(db, self.uid, number)
            commerce.activate(db, self.uid, number)

    def new_cart(self, names=()):
        """An empty cart. An unused one is reused, so numbers stay small."""
        with transaction(True) as db:
            old = store.user(db, self.uid)[2].limits
            kept = {k: old[k] for k in ("exclude", "avoid") if k in old}
            number = commerce.free_number(store.carts(db, self.uid))
            commerce.save(db, self.uid, Cart(number, {}, self._names(names), kept))
            commerce.activate(db, self.uid, number)
            return number

    @staticmethod
    def _names(names):
        names = list(dict.fromkeys(names))
        return [] if names == [ME] else names

    def serve(self, names, keep_dishes=False):
        """Put the right cart in use for these people. Returns (cart number, removed dishes).

        keep_dishes hands the current cart over to them. Otherwise a cart that already holds
        someone else's food is left alone.
        """
        names = self._names(names)
        with transaction(True) as db:
            cart = store.user(db, self.uid)[2]
            if cart.people == names:
                return cart.number, []
            if not cart.busy or keep_dishes:
                cart.people = names
                commerce.save(db, self.uid, cart)
                return cart.number, self._settle(db)
            p = store.profile(db, self.uid)
            for n, other in store.carts(db, self.uid).items():
                if (
                    other.busy
                    and other.people == names
                    and commerce.home(other)["city"] == p.city
                ):
                    commerce.activate(db, self.uid, n)
                    return n, []
        return self.new_cart(names), []

    def limits(self):
        with transaction() as db:
            return store.user(db, self.uid)[2].limits

    def keep_limits(self, limits):
        """Limits stay with the cart they were stated for, even after a page reload."""
        limits = {k: v for k, v in limits.items() if v}
        with transaction(True) as db:
            cart = store.user(db, self.uid)[2]
            if cart.limits != limits:
                cart.limits = limits
                commerce.write(db, self.uid, cart)  # Checkout checks limits itself.

    # Places

    def places(self):
        with transaction() as db:
            rows = db.execute(
                "SELECT label,city,address,lat,lng FROM places WHERE uid=? ORDER BY label",
                (self.uid,),
            )
            return [dict(r) for r in rows]

    def move(self, place):
        """Deliver somewhere else. Returns the new profile and what happened to the carts."""
        saved = next(
            (x for x in self.places() if x["label"].lower() == place.label.lower()),
            None,
        )
        p = self.profile()
        if saved and not (place.city or place.area or place.address or place.lat):
            spot = saved
        else:
            spot = locate(place, p.city)
        unsure = [k for k in p.unsure if k != "city"]
        p = Profile.model_validate({**p.model_dump(), **spot, "unsure": unsure})
        with transaction(True) as db:
            if place.label and not saved:
                count = db.execute(
                    "SELECT count(*) FROM places WHERE uid=?", (self.uid,)
                )
                if count.fetchone()[0] >= 10:
                    raise PolicyError("You can save up to 10 places.")
            if place.label:
                db.execute(
                    "INSERT OR REPLACE INTO places VALUES(?,?,?,?,?,?)",
                    (self.uid, place.label, p.city, p.address, p.lat, p.lng),
                )
            self._store_profile(db, p)
            self._settle(db, refocus=True)
            paused = [
                r
                for r in commerce.summaries(db, self.uid)
                if r.city and r.city != p.city
            ]
        return p, paused

    def forget_place(self, label):
        with transaction(True) as db:
            db.execute("DELETE FROM places WHERE uid=? AND label=?", (self.uid, label))

    # Tastes

    def _eaten(self, names):
        """Past orders for these people. What friends added to a group order is not theirs."""
        other = self.prefs().get("not_mine", [])
        past = [
            o
            for o in commerce.orders(self.uid)
            if o.status != "CANCELLED" and o.people == names and o.order_id not in other
        ]
        for o in past:
            o.items = [i for i in o.items if not i.who]
        return [o for o in past if o.items]

    def usual(self, names=()):
        """The basket these people repeat most in the last 20 orders. Ties go to the newest."""
        names = self._names(names)
        past = self._eaten(names)
        # Finished orders decide. One still on its way counts only when there is nothing else.
        past = [o for o in past if o.status == "DELIVERED"] or past
        baskets = [o.items for o in past]
        keys = [tuple(sorted((i.id, i.quantity) for i in b)) for b in baskets]
        return baskets[keys.index(max(keys, key=keys.count))] if keys else []

    def history(self, limit=15):
        """Patterns in this user's own completed orders, newest first. Nothing is guessed."""
        past = [o for o in self._eaten([]) if o.status == "DELIVERED"][:limit]
        food, spots, kinds = Counter(), Counter(), Counter()
        for o in past:
            food.update({plain(i.name) for i in o.items})
            spots[o.items[0].restaurant] += 1
            kinds[o.items[0].cuisine] += 1
        days = [int((time.time() - o.placed_at) // 86400) for o in past]
        recent = past[:5]
        return {
            "orders": past,
            "days": days,
            "dishes": food,
            "restaurants": spots,
            "cuisines": kinds,
            "fresh": bool(past) and days[0] <= STALE_DAYS,
            "veg_lately": len(recent) == 5
            and all(i.veg_type == "veg" for o in recent for i in o.items),
        }

    def taste(self, names=()):
        """Leanings learned from finished orders. Recent orders count more.

        They only change the order of suggestions. Diet, allergies and limits decide what may
        be suggested at all, and those are stored facts, never guesses.
        """
        names = self._names(names)
        cuisines, spots, food, spice, weight = Counter(), Counter(), Counter(), 0, 0
        past = self._eaten(names)
        for age, order in enumerate(past):
            w = 0.9**age
            cuisines[order.items[0].cuisine] += w
            spots[order.items[0].restaurant_id] += w
            for i in order.items:
                food[i.name] += w * i.quantity
                spice += w * i.spice_level * i.quantity
                weight += w * i.quantity
        return {
            "orders": len(past),
            "cuisines": [k for k, _ in cuisines.most_common(3)],
            "restaurants": [k for k, _ in spots.most_common(5)],
            "dishes": [k for k, _ in food.most_common(3)],
            "spice": round(spice / weight, 1) if weight else None,
        }


def plain(name):
    """A dish name without its size, so "Masala Dosa (Large)" counts as masala dosa."""
    return re.sub(r"\s*\([^)]*\)", "", name).strip()


def locate(place, near=""):
    """Turn a picked place into profile fields. Unknown spots are refused, not guessed."""
    if place.lat is not None and place.lng is not None:
        found = places.nearest(place.lat, place.lng)
        if not found:
            raise PolicyError(
                "Twiggy doesn't deliver there yet. Choose one of " + ", ".join(cities) + "."
            )  # fmt: skip
        city, area = found
        address = place.address or f"Current location near {area}"
        return {"city": city, "address": address, "lat": place.lat, "lng": place.lng}
    named = places.mentioned(f"{place.area} {place.address}", place.city or near)
    city = place.city or (named[0] if named else near)
    if named and named[0] == city and named[1]:
        address = place.address or named[1]
        if named[1].lower() not in address.lower():
            address += ", " + named[1]
        return {"city": city, "address": address, "lat": named[2], "lng": named[3]}
    if place.area:
        raise PolicyError(f"I don't know {place.area} in {city}. Pick a nearby area.")
    return {
        "city": city,
        "address": place.address or "City centre",
        "lat": None,
        "lng": None,
    }
