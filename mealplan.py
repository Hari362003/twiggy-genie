"""One meal for several people with different diets. An exact search, with no model involved.

Each person only ever gets dishes that suit them. Within the budget and time the best rated
combination wins. When nothing fits, the reason is worked out by lifting one limit at a time.
"""

import re

from pydantic import BaseModel

import nlu
from domain import NO_CAP, allowed, dishes, in_stock, item, restaurants

MAX_DINERS = 12
DIETS = {"jain": "Jain", "veg": "Vegetarian", "eggetarian": "Eggetarian", "nonveg": "Non-veg"}
_N = r"(\d+|" + "|".join(k for k in nlu.NUMBERS if k not in ("char", "do")) + r"|a|an)"
_KIND = r"(jains?|nonveg|veg|vegetarians?|veggies?|eggetarians?)"
# "Two veg and one Jain" are people. "Two veg biryani" is a dish.
GROUP = re.compile(rf"\b{_N} (?:are |is |of us are |people are )?{_KIND}(?=\s*(?:$|[,.;:&)]|(?:and|people|persons?|guests?|diners?|friends?|eaters?|in|under|within|for|{_N} {_KIND})\b))")  # fmt: skip
SIZE = re.compile(rf"\bfor {_N}\b(?! ?(?:min|rs|rupees))|\b{_N} (?:people|persons|of us|diners|friends|guests)\b")  # fmt: skip


class Diner(BaseModel):
    name: str
    diet: str
    allergens: list[str] = []


class Plan(BaseModel):
    restaurant_id: str
    restaurant: str
    total: int
    arrives_in: int
    picks: list  # (Diner, Item)


def count(word):
    return 1 if word in ("a", "an") else int(word) if word.isdecimal() else nlu.NUMBERS[word]


def diet(word):
    if word.startswith("jain"):
        return "jain"
    if word.startswith("egg"):
        return "eggetarian"
    return "nonveg" if word == "nonveg" else "veg"


# "One eats chicken" and "two are vegetarian" describe people as well.
EATS = re.compile(rf"\b{_N} (?:(?:of us |of them )?(?:eats?|have|has|takes?|wants?) (?:only )?|(?:is|are) )(chicken|meat|fish|mutton|eggs?|nonveg|veg(?:etarian)?|jain)\b")


def table(text):
    """The user's words, with every description of a person in the form GROUP reads."""
    words = {"chicken": "nonveg", "meat": "nonveg", "fish": "nonveg", "mutton": "nonveg", "egg": "eggetarian", "eggs": "eggetarian"}
    return EATS.sub(lambda m: f"{m[1]} {words.get(m[2], m[2])},", nlu.clean(text))


def asked(text):
    """Is this a request to plan a meal for a table?"""
    t = table(text)
    return bool(
        re.search(r"\bplan\b", t)
        and (SIZE.search(t) or GROUP.search(t) or re.search(r"\b(?:dinner|lunch|meal|group|party|everyone)\b", t))
        or len(GROUP.findall(t)) > 1
    )  # fmt: skip


def people(text):
    """(how many people, the diners described) from the user's own words."""
    t = table(text)
    found = []
    for n, kind, *_ in GROUP.findall(t):
        found += [diet(kind)] * count(n)
    m = SIZE.search(t)
    size = count(next(x for x in m.groups() if x)) if m else len(found)
    names, seen = [], {}
    for d in found:
        seen[d] = seen.get(d, 0) + 1
        names.append(Diner(name=f"{DIETS[d]} guest {'ABCDEFGHIJKL'[(seen[d] - 1) % 12]}", diet=d))
    return max(size, len(found)), names


def menus(p, max_eta):
    """Dishes that can be delivered in time, by restaurant. Desserts are not a meal."""
    found = {}
    for d in dishes.values():
        r = restaurants[d["restaurant_id"]]
        if r["city"] == p.city and r["is_open"] and in_stock(d) and r["cuisine"] != "Desserts":
            i = item(d, p)
            if i.arrives_in <= max_eta:
                found.setdefault(r["id"], []).append(i)
    return found


def useful(menu, diner, exclude):
    """Dishes worth considering: cheaper ones first, then only those that are better rated."""
    fits = [
        i
        for i in menu
        if allowed(i.model_dump(), diner.diet, diner.allergens)
        and allowed(i.model_dump(), "nonveg", exclude)
    ]
    kept = []
    for i in sorted(fits, key=lambda i: (i.price, -(i.rating or 0), i.arrives_in, i.id)):
        if not kept or (i.rating or 0) > (kept[-1].rating or 0):
            kept.append(i)
    return kept


def best(menu, diners, cap, exclude):
    """The best rated choice for everyone within the cap, or None. Exact, not a guess."""
    totals = {0: (0.0, [])}
    for diner in diners:
        step = {}
        for spent, (score, picks) in totals.items():
            for i in useful(menu, diner, exclude):
                cost, value = spent + i.price, round(score + (i.rating or 0), 1)
                if cost <= cap and (cost not in step or value > step[cost][0]):
                    step[cost] = (value, [*picks, i])
        totals = step
    if not totals:
        return None
    cost = min(totals, key=lambda c: (-totals[c][0], c))
    return cost, totals[cost][0], totals[cost][1]


def solve(p, diners, cap=NO_CAP, max_eta=10000, exclude=(), sort="rating"):
    """The best plan at a single restaurant, or None."""
    limit = min(cap, 100 * 100 * len(diners))
    options = []
    for rid, menu in menus(p, max_eta).items():
        if found := best(menu, diners, limit, exclude):
            cost, score, picks = found
            options.append((cost, score, max(i.arrives_in for i in picks), rid, picks))
    if not options:
        return None
    order = {
        "price": lambda o: (o[0], o[2], -o[1], o[3]),
        "eta": lambda o: (o[2], -o[1], o[0], o[3]),
        "rating": lambda o: (-o[1], o[2], o[0], o[3]),
    }[sort]
    cost, _, eta, rid, picks = min(options, key=order)
    return Plan(
        restaurant_id=rid,
        restaurant=restaurants[rid]["name"],
        total=cost,
        arrives_in=eta,
        picks=list(zip(diners, picks)),
    )


def obstacle(p, diners, cap, max_eta, exclude=()):
    """Which single limit stands in the way, in words the host can act on."""
    if cap < NO_CAP and (x := solve(p, diners, NO_CAP, max_eta, exclude, "price")):
        return f"The lowest total for everyone is ₹{x.total}, above your ₹{cap}. Raise the budget?"
    if max_eta < 10000 and (x := solve(p, diners, cap, 10000, exclude, "eta")):
        return f"The quickest that suits everyone takes about {x.arrives_in} minutes. Allow more time?"
    for d in diners:
        if not solve(p, [d], NO_CAP, 10000, exclude):
            return f"No open restaurant in {p.city} has a dish for the {DIETS[d.diet]} diner. Everyone else could still be served, but I won't leave anyone out. Would you like to try another time or order separately?"
    return "No single restaurant suits everyone within those limits. Split it into separate carts?"
