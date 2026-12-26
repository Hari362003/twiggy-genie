"""Immutable catalogue and pure policy functions."""

import json
import math
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

DATA = Path(__file__).parent / "data"


def load(name):
    return {
        x["id"]: x
        for x in json.loads((DATA / f"{name}.json").read_text(encoding="utf8"))
    }


restaurants = load("restaurants")
dishes = load("dishes")
cities = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.076, 72.8777),
    "Delhi": (28.6139, 77.209),
    "Hyderabad": (17.385, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}
Diet = Literal["veg", "jain", "eggetarian", "nonveg"]


CITY_ALIASES = {
    "Bangalore": "Bengaluru",
    "Bombay": "Mumbai",
    "New Delhi": "Delhi",
    "Madras": "Chennai",
}
DIET_ALIASES = {
    "vegetarian": "veg",
    "non_veg": "nonveg",
    "non_vegetarian": "nonveg",
    "nonvegetarian": "nonveg",
    "egg": "eggetarian",
}
ALLERGENS = {"peanut", "tree_nut", "nut", "gluten", "soy", "egg", "dairy", "shellfish"}
# Everyday words mapped to the catalogue's allergen labels.
ALLERGEN_ALIASES = {
    "groundnut": "peanut",
    "moongphali": "peanut",
    "treenut": "tree_nut",
    "cashew": "tree_nut",
    "almond": "tree_nut",
    "walnut": "tree_nut",
    "pistachio": "tree_nut",
    "kaju": "tree_nut",
    "badam": "tree_nut",
    "milk": "dairy",
    "lactose": "dairy",
    "doodh": "dairy",
    "cheese": "dairy",
    "wheat": "gluten",
    "maida": "gluten",
    "soya": "soy",
    "soybean": "soy",
    "anda": "egg",
    "prawn": "shellfish",
    "shrimp": "shellfish",
    "crab": "shellfish",
}


def normalize(s):
    """Map an allergen word to its catalogue label. Unknown words pass through."""
    s = s.lower().strip().replace(" ", "_").replace("-", "_")
    for form in (s, s.removesuffix("s")):
        if form in ALLERGENS:
            return form
        if form in ALLERGEN_ALIASES:
            return ALLERGEN_ALIASES[form]
    return s


class Profile(BaseModel):
    city: str
    diet: Diet
    allergens: list[str] = []
    budget: int = Field(default=500, gt=0, le=100000)
    address: str = Field(default="City centre", min_length=1, max_length=250)
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)
    # What a new guest has not said yet. The stored value is only a safe default until then.
    unsure: list[Literal["diet", "city"]] = []

    @field_validator("diet", mode="before")
    @classmethod
    def diet_name(cls, v):
        key = str(v).lower().strip().replace("-", "_").replace(" ", "_")
        return DIET_ALIASES.get(key, key)

    @field_validator("budget", mode="before")
    @classmethod
    def default_budget(cls, v):
        return 500 if v is None else v

    @field_validator("city")
    @classmethod
    def city_exists(cls, v):
        name = v.strip().title()
        name = CITY_ALIASES.get(name, name)
        if name not in cities:
            raise ValueError("Unsupported city. Choose from " + ", ".join(cities))
        return name

    @field_validator("allergens")
    @classmethod
    def known(cls, v):
        a = list(dict.fromkeys(normalize(s) for s in v if s.strip()))
        unknown = sorted(set(a) - ALLERGENS)
        if unknown:
            # Accepting an allergy that the data cannot check would be unsafe.
            raise ValueError(
                f"Cannot verify {', '.join(unknown)} from the menu data. "
                "Supported: " + ", ".join(sorted(ALLERGENS))
            )
        return a

    @model_validator(mode="after")
    def coordinates(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Supply both coordinates")
        return self


STRICTEST = ["jain", "veg", "eggetarian", "nonveg"]


def together(me, people, names):
    """One profile that suits everyone eating. No names means the account holder alone.

    Diets nest, so the strictest one suits all. Allergies add up. A name that is no longer
    saved counts as the account holder, which never loosens a rule by accident.
    """
    if not names:
        return me
    known = {k.lower(): v for k, v in people.items()}
    group = [
        known.get(n.lower(), {"diet": me.diet, "allergens": me.allergens})
        for n in names
    ]
    # A person whose diet was never given counts as vegetarian until the user answers.
    return me.model_copy(
        update={
            "diet": min((g["diet"] or "veg" for g in group), key=STRICTEST.index),
            "allergens": sorted({a for g in group for a in g["allergens"]}),
        }
    )


Payment = Literal["cod", "upi", "card"]


class Item(BaseModel):
    id: str
    name: str
    restaurant_id: str
    restaurant: str
    cuisine: str
    price: int
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    eta: int
    rating: float
    restaurant_rating: float
    quantity: int = 1
    who: str | None = None  # The friend who added it to a group order.


class Restaurant(BaseModel):
    """Projection for clients. The free-text description is deliberately absent."""

    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    is_open: bool
    open_hours: str
    travel_minutes: int
    deliverable: bool


class Order(BaseModel):
    order_id: str
    status: str
    total: int
    items: list[Item]
    address: str = ""
    eta: int = 0
    cart: int = 1
    people: list[str] = []
    payment_method: Payment = "cod"
    payment_status: str = "SIMULATED"
    delivery_note: str = ""
    placed_at: float = 0


class CartSummary(BaseModel):
    number: int
    active: bool = False
    restaurant_id: str = ""
    restaurant: str = ""
    city: str = ""
    people: list[str] = []
    quantity: int = 0
    total: int = 0
    eta: int = 0
    problem: str | None = None


class Result(BaseModel):
    ok: bool = True
    error: str | None = None
    note: str | None = None
    restaurants: list[Restaurant] = []
    items: list[Item] = []
    total: int = 0
    confirmation_id: str | None = None
    expires_at: float | None = None
    needs_extra_confirmation: bool = False
    extra_confirmation_reasons: list[str] = []
    address: str | None = None
    delivery_note: str = ""
    order: Order | None = None
    cart: int | None = None
    people: list[str] = []
    carts: list[CartSummary] = []
    left_out: dict[str, int] = {}


class PolicyError(ValueError):
    pass


def allowed(d, diet, allergens):
    a = {normalize(x) for x in allergens}
    if "nut" in a:
        a.update(["tree_nut", "peanut"])
    if set(d["allergens"]) & a:
        return False
    return (
        diet == "nonveg"
        or (diet == "eggetarian" and d["veg_type"] != "nonveg")
        or (d["veg_type"] == "veg" and (diet != "jain" or d["jain_friendly"]))
    )


NO_CAP = 100000


def broken(limits, items, total):
    """Why a basket breaks what the user said about it in chat, if it does."""
    for i in items:
        d = i.model_dump()
        name = i.name + (f" for {i.who}" if i.who else "")
        if not allowed(d, "nonveg", limits.get("exclude", [])):
            return f"{name} contains {', '.join(i.allergens).replace('_', ' ')}, which you asked to avoid."
        # "Veg dosa" describes what the host eats. Friends state their own diet.
        if not i.who and not allowed(d, limits.get("diet") or "nonveg", []):
            return f"{i.name} is not {limits['diet']}."
    cap = limits.get("max_price", NO_CAP)
    if cap < NO_CAP and total > cap:
        return f"Your cart is ₹{total}, over the ₹{cap} you asked for."


def blockers(d, allergens):
    """The allergens of a dish that this list forbids."""
    a = {normalize(x) for x in allergens}
    if "nut" in a:
        a.update(["tree_nut", "peanut"])
    return sorted(set(d["allergens"]) & a)


def travel(p, r):
    lat, lng = cities[p.city] if p.lat is None else (p.lat, p.lng)
    dy = math.radians(r["lat"] - lat)
    dx = math.radians(r["lng"] - lng)
    h = (
        math.sin(dy / 2) ** 2
        + math.cos(math.radians(lat))
        * math.cos(math.radians(r["lat"]))
        * math.sin(dx / 2) ** 2
    )
    return math.ceil(2 * 6371 * math.asin(math.sqrt(min(1, h))) * 60 / 30)


def item(d, p, n=1, who=None):
    r = restaurants[d["restaurant_id"]]
    return Item(
        **d,
        restaurant=r["name"],
        restaurant_rating=r["rating"],
        cuisine=r["cuisine"],
        eta=d["prep_minutes"] + travel(p, r),
        quantity=n,
        who=who,
    )


def place(p, r):
    return Restaurant(
        **{k: r[k] for k in ("id", "name", "city", "cuisine", "rating", "is_open")},
        open_hours=r["open_hours"],
        travel_minutes=travel(p, r),
        deliverable=r["is_open"] and r["city"] == p.city,
    )


def in_stock(d):
    """The supplied data has no stock field, so every dish counts as available without one."""
    return d.get("in_stock", True)


def check(p, d):
    r = restaurants[d["restaurant_id"]]
    if not r["is_open"]:
        raise PolicyError(f"{r['name']} is closed and cannot take orders.")
    if not in_stock(d):
        raise PolicyError(f"{d['name']} is sold out at {r['name']}.")
    if r["city"] != p.city:
        raise PolicyError(f"{r['name']} does not deliver to {p.city}.")
    if not allowed(d, p.diet, p.allergens):
        raise PolicyError("Blocked by diet or allergy profile.")


def menu(p, restaurant_id):
    r = restaurants.get(restaurant_id)
    if not r:
        raise PolicyError("Unknown restaurant.")
    offered = [d for d in dishes.values() if d["restaurant_id"] == restaurant_id]
    offered = [d for d in offered if in_stock(d)]
    safe = [item(d, p) for d in offered if allowed(d, p.diet, p.allergens)]
    notes = []
    if len(safe) < len(offered):
        notes.append(
            f"{len(offered) - len(safe)} dishes hidden by the diet or allergy profile."
        )
    if not r["is_open"]:
        notes.append("Closed now. Orders are not accepted.")
    elif r["city"] != p.city:
        notes.append(f"Does not deliver to {p.city}.")
    return Result(restaurants=[place(p, r)], items=safe, note=" ".join(notes) or None)


SORTS = {
    "rating": lambda i: (-i.rating, i.eta, i.price, i.id),
    "price": lambda i: (i.price, i.eta, -i.rating, i.id),
    "eta": lambda i: (i.eta, -i.rating, i.price, i.id),
}


def search(
    p,
    query="",
    cuisine="",
    restaurant_id="",
    max_price=100000,
    min_rating=0,
    max_eta=10000,
    min_spice=0,
    max_spice=5,
    diet=None,
    exclude=(),
    limit=12,
    restaurant_name="",
    offset=0,
    sort="rating",
    veg_only=False,
):
    unknown = sorted({normalize(x) for x in exclude} - ALLERGENS)
    if unknown:
        raise PolicyError(f"Cannot verify {', '.join(unknown)} from the menu data.")
    words = query.lower().split()
    left_out = {}  # Dishes with this name that only a saved allergy removed.

    def matches(by_restaurant):
        for d in dishes.values():
            r = restaurants[d["restaurant_id"]]
            if r["city"] != p.city or not r["is_open"] or not in_stock(d):
                continue
            if restaurant_id and r["id"] != restaurant_id:
                continue
            if restaurant_name.lower() not in r["name"].lower():
                continue
            if cuisine.lower() not in r["cuisine"].lower() or r["rating"] < min_rating:
                continue
            text = f"{r['name']} {r['cuisine']}" if by_restaurant else d["name"]
            if not all(w in text.lower() for w in words):
                continue
            if d["price"] > max_price or not min_spice <= d["spice_level"] <= max_spice:
                continue
            if veg_only and d["veg_type"] != "veg":
                continue
            if not allowed(d, diet or p.diet, exclude) or not allowed(d, p.diet, []):
                continue
            if not allowed(d, p.diet, p.allergens):
                if words and not by_restaurant:
                    for a in blockers(d, p.allergens):
                        left_out[a] = left_out.get(a, 0) + 1
                continue
            i = item(d, p)
            if i.eta <= max_eta:
                yield i

    found, note = list(matches(False)), None
    if not found and words:
        found = list(matches(True))
        if found:
            note = "No dish has that name. These restaurants match it instead."
    found.sort(key=SORTS[sort])
    page = found[offset : offset + limit]
    ids = list(dict.fromkeys(i.restaurant_id for i in page))
    return Result(
        items=page,
        restaurants=[place(p, restaurants[k]) for k in ids],
        note=note,
        left_out=left_out,
    )
