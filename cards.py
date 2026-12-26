"""What the browser draws next to a reply: restaurant and dish cards."""

from pydantic import BaseModel, Field

from domain import restaurants as places


class Dish(BaseModel):
    id: str
    name: str
    price: int
    veg_type: str
    spice_level: int
    rating: float | None = None
    rating_count: int | None = None
    allergens: list[str] = []
    allergens_known: bool = True
    arrives_in: int = 0


class Card(BaseModel):
    """A restaurant, with the dish that answers the request when there is one."""

    restaurant_id: str
    restaurant: str
    city: str = ""
    cuisine: str
    rating: float | None = None  # The restaurant's own rating. A dish has its own.
    rating_count: int | None = None
    arrives_in: int
    price_from: int
    dishes: int
    dish: Dish | None = None
    tag: str = ""


class Offer(BaseModel):
    """A choice Genie showed. The browser echoes it so "the second one" has a meaning.

    It carries no authority: commerce validates the dish again when it is added. Without a
    dish it stands for a restaurant, and picking it opens the menu.
    """

    dish_id: str = Field("", max_length=20)
    name: str = Field(max_length=120)
    quantity: int = Field(1, ge=1, le=99)
    restaurant_id: str = Field("", max_length=20)
    replace_id: str = Field("", max_length=20)  # The cart line this would take the place of.


def show(i):
    return Dish(**i.model_dump(include=set(Dish.model_fields)))


def card(i):
    """One dish as a card, for example in a comparison."""
    return restaurants([i])[0]


def restaurants(items, taste=None, first="", limit=8, dish=True, ranked=False):
    """One card per restaurant, best dish first. Items arrive in the order the user asked for.

    Past favourites move up only when the user did not ask for the cheapest or the fastest.
    """
    groups = {}
    for i in items:
        groups.setdefault(i.restaurant_id, []).append(i)
    taste = taste or {}
    before, liked = taste.get("restaurants", []), taste.get("cuisines", [])[:1]
    keys = list(groups)

    def score(k):
        fond = 0 if ranked else (k in before) + (groups[k][0].cuisine in liked)
        return (k != first, -fond, keys.index(k))

    cards = []
    for k in sorted(keys, key=score)[:limit]:
        group = groups[k]
        i = group[0]
        cards.append(
            Card(
                restaurant_id=k,
                restaurant=i.restaurant,
                cuisine=i.cuisine,
                city=places[k]["city"],
                rating=i.restaurant_rating,
                rating_count=i.restaurant_rating_count,
                arrives_in=i.arrives_in if dish else min(x.arrives_in for x in group),
                price_from=min(x.price for x in group),
                dishes=len(group),
                dish=show(i) if dish else None,
                tag="In your cart"
                if k == first
                else "Ordered before"
                if k in before
                else "",
            )
        )
    return cards
