"""Deterministic English and Hinglish parsing. Pure functions, no I/O.

Limits are read first and cut out of the text, so whatever number remains is a quantity.
That order matters: "under 300" must never become a quantity, and "10 dosas" never a price.
"""

import re

from pydantic import BaseModel, Field

import places
from domain import ALLERGENS, Diet, cities, dishes, normalize, restaurants

NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15,
    "twenty": 20, "dozen": 12, "couple": 2, "ek": 1, "teen": 3, "char": 4,
    "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6, "saat": 7, "aath": 8, "das": 10,
}  # fmt: skip
SPELLINGS = {
    "biriyani": "biryani", "briyani": "biryani", "biriani": "biryani",
    "panner": "paneer", "panir": "paneer", "dosai": "dosa", "dosha": "dosa",
    "idly": "idli", "daal": "dal", "wada": "vada", "parantha": "paratha",
    "noodle": "noodles", "murgh": "chicken", "machli": "fish", "chawal": "rice",
    "anda": "egg", "jhinga": "prawn", "manchurian's": "manchurian",
    "poori": "puri", "momo": "momos",
}  # fmt: skip
SIZES = {"large", "regular", "special", "combo", "coastal"}
# Words from the menu itself, plus common foods we do not sell so that we can say so.
ABSENT = {
    "pizza", "burger", "pasta", "sushi", "momo", "samosa", "kebab", "sandwich",
    "taco", "shawarma", "kulfi", "icecream", "soup", "naan", "roti", "coffee",
    "plain", "palak", "malai", "tandoori", "podi", "uttapam", "pongal", "poha", "lassi", "chai",
    "falafel", "ramen", "korma", "nihari", "haleem", "appam", "puttu", "parotta", "gobi", "bhindi",
    "rajma", "chapati", "milkshake", "momos", "fries", "salmon", "steak", "tea", "juice", "waffle", "pancake",
}  # fmt: skip
VOCAB = (
    {w for d in dishes.values() for w in re.findall(r"[a-z]+", d["name"].lower())}
    - SIZES
    - {"veg"}
) | ABSENT
CUISINES = {
    "south indian": "South Indian", "north indian": "North Indian",
    "street food": "Street Food", "seafood": "Seafood", "chinese": "Chinese",
    "healthy": "Healthy", "dessert": "Dessert", "desserts": "Dessert",
    "something sweet": "Dessert", "meetha": "Dessert", "mithai": "Dessert",
}  # fmt: skip
# Exclusions people ask for that the dataset cannot confirm.
UNVERIFIABLE = {
    "sesame", "mustard", "celery", "lupin", "fish", "onion", "garlic",
    "mushroom", "coconut", "sugar", "msg", "pyaz", "lehsun", "corn",
}  # fmt: skip
NAMES = {r["name"].lower(): r["name"] for r in restaurants.values()}
MONEY = r"(?:₹|rs\.?|inr|rupees)?\s*"
NEGATION = (
    r"(?:no|without|avoid|minus|skip|not|bina|allergic to|allergy to|(?:can't|cannot|cant|"
    r"don't|dont|do not|can not) (?:eat|have|want|like))"
)


class Plan(BaseModel):
    query: str = ""
    cuisine: str = ""
    restaurant_name: str = ""
    quantity: int = Field(1, ge=1)
    diet: Diet | None = None
    nonveg: bool = False
    exclude: list[str] = []
    avoid: list[str] = []
    unverifiable: list[str] = []
    max_price: int = 100000
    strict: bool = False  # "Under 300" means less than 300, so max_price holds 299.
    max_eta: int = 10000
    min_spice: int = 0
    max_spice: int = 5
    min_rating: float = 0
    sort: str = "rating"
    counted: bool = False
    each: bool = False
    clarify: bool = False
    surprise: bool = False


def singular(w):
    w = SPELLINGS.get(w, w)
    if w in VOCAB:
        return w
    for end in ("es", "s"):
        stem = w.removesuffix(end)
        stem = SPELLINGS.get(stem, stem)
        if stem in VOCAB:
            return stem
    return w


_UNITS = {k: NUMBERS[k] for k in "one two three four five six seven eight nine ten eleven twelve fifteen".split()} | {
    "a": 1, "thirteen": 13, "fourteen": 14, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}  # fmt: skip
_TENS = {w: 10 * n for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_ONES = "|".join(w for w in _UNITS if w != "a")
_TAIL = rf"(?:(?P<tens>{'|'.join(_TENS)})(?:[ -](?P<ones>{_ONES})\b)?|(?P<unit>{_ONES}))"
_SPOKEN = re.compile(
    rf"\b(?:(?P<thousands>a|\d+|{_ONES}) thousand\b)?\s*(?:(?P<hundreds>a|\d+|{_ONES}) hundred\b)?(?:\s*(?:and )?{_TAIL}\b)?"
)


def digits(t):
    """ "Two hundred and fifty" is 250. Left alone, its "two" would be read as a quantity."""

    def value(m):
        g = m.groupdict()
        if not (g["thousands"] or g["hundreds"] or g["tens"]):
            return m[0]
        n = sum(size * (_UNITS.get(g[k]) or int(g[k])) for k, size in (("thousands", 1000), ("hundreds", 100)) if g[k])
        n += _TENS.get(g["tens"], 0) + _UNITS.get(g["ones"] or g["unit"], 0)
        return " " * m[0].startswith(" ") + str(n)

    return _SPOKEN.sub(value, t)


# "Nothing above 200" and "don't go over 200" are limits, whatever word carries the "not".
CEILING = re.compile(
    r"\b(?:no(?:t|thing)?|never|(?:do|ca|wo|should|must)n't|cannot|dont|cant)(?: [a-z']+){0,3}? (?:above|over|more than|beyond|past|exceed(?:ing)?|cross(?:ing)?|higher than|costlier than)(?= ?(?:₹|rs\.?|inr)? ?\d{2,})"
    r"|\b(?:i(?:'ve| have)? (?:only )?(?:have|got|only)|(?:my )?(?:limit|cap|max(?:imum)?)(?: is| of)?|keep it (?:within|to)|can (?:only )?spend)(?= (?:only |just )?(?:₹|rs\.?|inr)? ?\d{2,}(?! ?(?:min|people|of us|friends|guests|dish|item)))"
)


def clean(t):
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", t.lower().replace("’", "'"))  # ₹1,500 is one number.
    t = CEILING.sub("up to", digits(t))
    t = re.sub(r"\b(\d{2,}) (?:or|and) (?:below|under|lower|less|cheaper)\b", r"\1 or less", t)
    t = re.sub(r"\b(?:gol ?gapp[ae]s?|gulgappas?|ph?uchkas?|panipuris?)\b", "pani puri", t)
    t = re.sub(r"\bnon[- ]?veg(?:etarian)?(s?)\b", r"nonveg\1", t)
    t = re.sub(r"\bnonvegs\b", "nonveg", t)
    t = re.sub(r"\bice[- ]creams?\b", "icecream", t)
    t = re.sub(r"\b(?:(?:not|never|no longer) allergic|no allerg(?:y|ies)) to (?:(?!(?:but|however|though|and i)\b)[a-z]+ ?)+", " ", t)
    t = re.sub(r"\bget rid of\b", "remove", t)
    return re.sub(r"\s+", " ", t).strip()


def food_words(t):
    """Dish words in order, plus a size when it qualifies a dish."""
    words = [singular(w) for w in re.findall(r"[a-z']+", t)]
    found = [w for w in words if w in VOCAB]
    if found:
        found += [w for w in words if w in SIZES]
    return list(dict.fromkeys(found))


def exclusions(t, p):
    """Consume the words after a negation while they name ingredients or dishes."""

    def record(word):
        base = word.removesuffix("s")
        if normalize(word) in ALLERGENS:
            p.exclude.append(normalize(word))
        elif base in UNVERIFIABLE or word in UNVERIFIABLE:
            p.unverifiable.append(base)
        elif singular(word) in VOCAB:
            p.avoid.append(singular(word))
        else:
            return False
        return True

    def forward(m):
        rest = m[2]
        while True:
            step = re.match(r"\s*(?:,|and|or|aur|any|the)?\s*(tree nuts?|[a-z]+)", rest)
            if not step:
                break
            # "no egg and dosa" excludes egg and orders dosa. "no egg or dosa" excludes both.
            joined = re.match(r"\s*(?:,|and|aur)\s", step[0])
            word = step[1]
            if joined and normalize(word) not in ALLERGENS and word not in UNVERIFIABLE:
                break
            if not record(word):
                break
            rest = rest[step.end() :]
        if rest == m[2] and m[1].startswith("allerg"):
            unknown = re.match(r"\s*([a-z]+)", rest)
            if unknown and unknown[1] not in {"nothing", "anything"}:
                p.unverifiable.append(unknown[1])
                rest = rest[unknown.end() :]
        return " " + rest

    # Trailing forms: "gluten free", "peanut allergy", "dairy nahi", "eggless".
    t = re.sub(
        r"\b(tree nut|[a-z]+?)(?:[- ]free|s?(?: se)? allergy|s? intoleran(?:t|ce)| ke bina| nahi| mat (?:dalna|daalna))\b",
        lambda m: " " if record(m[1]) else m[0],
        t,
    )
    if "eggless" in t:
        p.exclude.append("egg")
        t = t.replace("eggless", " ")
    for _ in range(4):  # Several negations may follow each other.
        new = re.sub(rf"\b({NEGATION})\b(.*)$", forward, t, count=1)
        if new == t:
            break
        t = new
    return t


def extract(text):
    p = Plan()
    t = clean(text)

    def cut(pattern, group=1):
        nonlocal t
        m = re.search(pattern, t)
        if m:
            t = t[: m.start()] + " " + t[m.end() :]
            return m[group]

    # Restaurant names contain dish words, so remove them before looking for dishes.
    for low in sorted(NAMES, key=len, reverse=True):
        if re.search(rf"\b{re.escape(low)}\b", t):
            p.restaurant_name = NAMES[low]
            t = re.sub(rf"\b(?:from |at |of |for )?{re.escape(low)}\b", " ", t)
            break
    else:
        named = re.search(
            r"\b(?:from|menu (?:of|for|at)) (?!an? |any|the |some|which|there)"
            r"([a-z' ]+? \d+|[a-z' ]+?)(?=$|[,.?!]| under | within | below | please| for )",
            t,
        )
        if named:
            p.restaurant_name = named[1].strip()
            t = t.replace(named[0], " ")

    half = cut(r"\b(?:in |within |under )?(half an hour|aadhe ghante)\b")
    eta = cut(
        r"\b(?:in|within|under|less than|below|max|before)?\s*(\d+)\s*-?\s*min(?:ute)?s?\b"
    )
    hour = None if half or eta else cut(r"\b(?:in|within|under) (an hour|1 hour)\b")
    p.max_eta = 30 if half else int(eta) if eta else 60 if hour else 10000

    stars = cut(
        r"\b(?:at least |above |over |minimum |rated |rating )*(\d(?:\.\d)?)\s*\+?\s*(?:stars?|rating|rated)\b"
    ) or cut(r"\brat(?:ed|ing)(?: of| above| over| at least)* (\d(?:\.\d)?)\+?")
    p.min_rating = float(stars) if stars else 0

    level = cut(r"\bspice (?:level )?(?:under |below |max |up to |at most )?([1-5])\b")

    strict = cut(
        rf"\b(?:under|below|less than|cheaper than)\s*{MONEY}(\d+)(?:\s*(?:rs|rupees|bucks|inr)\b)?"
    )
    soft = None
    if not strict:
        soft = (
            cut(
                rf"\b(?:within|upto|up to|max(?:imum)?|at most|not? more than|budget(?: is| of)?)\s*{MONEY}(\d+)(?:\s*(?:rs|rupees|bucks|inr)\b)?"
            )
            or cut(
                rf"{MONEY}(\d+)\s*(?:rs|rupees|bucks|inr)?\s*(?:ke andar|ke under|se kam|tak|or less|max|budget)\b"
            )
            or cut(r"(?:₹|\brs\.?)\s*(\d+)")
            or cut(r"\bfor (\d{3,})\b(?! (?:people|of|guests|persons))")
            or cut(r"\b(\d{3,})(?= (?:each|per (?:person|head|plate))\b)")
            or cut(r"\b(\d+)\s*(?:rs|rupees|bucks|inr)\b")
        )
    if strict:
        p.max_price, p.strict = int(strict) - 1, True
    elif soft:
        p.max_price = int(soft)

    # Read "not spicy" before exclusions take the "not" away and leave "spicy".
    bland = cut(
        r"\b((?:no|zero|without(?: any)?) (?:spice|spices|chilli|mirchi)|bina mirchi?(?: ke| wala)?|not spicy at all|not at all spicy)\b"
    )
    mild = cut(
        r"\b((?:not|non)[ -](?:very |so |that )?(?:spicy|hot)|(?:can't|cannot|cant|don't|dont|do not|can not) (?:really )?(?:eat|have|want|like|handle) (?:very |too |so |anything |it )*(?:spicy|spice)|(?:avoid|no|isn't) spicy|nothing (?:too |very )?spicy|(?:spicy|teekha|tikha) (?:nahi|nahin|mat|na)(?: chahiye)?)\b"
    )
    some = cut(r"\b((?:but )?not too (?:spicy|hot))\b")

    t = exclusions(t, p)

    if re.search(r"\bvegan\b", t):
        p.diet = "veg"
        p.exclude += ["dairy", "egg"]
    if re.search(r"\bjain\b", t):
        p.diet = "jain"
    elif re.search(r"\b(?:veg|vegetarian|veggie|shakahari)\b", t):
        p.diet = "veg"
    p.nonveg = bool(re.search(r"\b(?:nonveg|meat|maans)\b", t))

    if level:
        p.max_spice = int(level)
    elif bland or mild:
        p.max_spice = 1 if bland else 2
    elif some:
        p.min_spice, p.max_spice = 2, 3
    elif re.search(
        r"\b(?:medium|not too spicy|but not (?:too|very)|mildly spicy)\b", t
    ):
        p.min_spice, p.max_spice = 2, 3
    elif re.search(
        r"\b(?:mild|less spicy|not (?:very |so )?spicy|low spice|non spicy|kam (?:teekha|tikha|mirchi|spicy)|bland)\b",
        t,
    ):
        p.max_spice = 2
    elif re.search(r"\b(?:spicy|teekha|tikha|teekhi|hot and spicy|chatpata)\b", t):
        p.min_spice = 4

    if re.search(
        r"\b(?:cheap|cheapest|cheaper|sasta|sabse sasta|budget friendly)\b", t
    ):
        p.sort = "price"
    elif re.search(
        r"\b(?:fast|fastest|quick|quickest|quickly|asap|jaldi|soonest|urgent(?:ly)?|in a (?:rush|hurry))\b", t
    ):
        p.sort = "eta"

    for phrase, cuisine in CUISINES.items():
        if re.search(rf"\b{phrase}\b", t):
            p.cuisine = cuisine
            t = t.replace(phrase, " ")
            break

    words = [w for w in food_words(t) if w not in p.avoid]
    p.query = " ".join(words)
    if re.search(r"\blight\b", t) and not p.query and not p.cuisine:
        p.query = "salad"

    t = re.sub(r"\b(?:cheaper|spicier|milder|this|that|first|which|other|another|good|nice) one\b", " ", t)  # fmt: skip
    number = re.search(r"\b(\d+)\b", t)
    if number:
        p.quantity, p.counted = max(1, int(number[1])), True
    else:
        m = re.search(rf"\b({'|'.join(NUMBERS)})\b", t)
        # "do" is Hindi for two and an English verb, so it needs food or a portion after it.
        hindi = re.search(r"\bdo (plates?|[a-z]+)", t)
        if hindi and (hindi[1].startswith("plate") or singular(hindi[1]) in VOCAB):
            p.quantity, p.counted = 2, True
        elif m:
            p.quantity, p.counted = NUMBERS[m[1]], True

    open_choice = re.search(
        r"\b(?:anything|whatever|surprise me|kuch bhi|you choose|your choice|you decide|(?:they|you) recommend)\b",
        t,
    )
    p.surprise = bool(open_choice)
    # Limits cover the total, unless the user prices each portion.
    p.each = bool(re.search(r"\b(?:each|apiece|per (?:plate|piece|portion|person|dish))\b", t))  # fmt: skip
    if p.each and p.max_price < 100000:
        p.max_price *= p.quantity

    p.clarify = not (
        p.query
        or p.cuisine
        or p.restaurant_name
        or p.diet
        or p.nonveg
        or p.exclude
        or p.min_spice
        or p.max_spice < 5
        or p.max_price < 100000
        or p.max_eta < 10000
        or p.min_rating
        or p.sort != "rating"
        or open_choice
    )
    return p


def split_dishes(text):
    """Return (joiner, plans) when several dishes are named: "a dosa and two idli"."""
    whole = extract(text)
    t = clean(text)
    for joiner, pattern in (
        ("or", r"\s+(?:or|ya)\s+"),
        ("and", r"\s*(?:,|&|\+|\band\b|\baur\b|\bplus\b|\bwith\b)\s*"),
    ):
        parts = [extract(x) for x in re.split(pattern, t) if x.strip()]
        named = [x for x in parts if x.query]
        if len(named) > 1:
            return joiner, [
                whole.model_copy(update={"query": x.query, "quantity": x.quantity})
                for x in named
            ]
    return "", [whole]


# Words that ask for food without saying which.
VAGUE = set(
    "a an the some any something nice good great tasty yummy delicious best food meal dish eat order get "
    "give me my i i'm im am want need would like to for please can could you have hungry starving craving "
    "lunch dinner breakfast brunch snack today tonight now right really very so and hi hey hello genie "
    "kuch khana accha acha achha bhook lagi hai mujhe chahiye do".split()
)


def vague(text):
    """ "Something nice" or "I'm hungry": a request with nothing to search for."""
    words = re.findall(r"[a-z0-9']+", clean(text))
    return bool(words) and extract(text).clarify and set(words) <= VAGUE


# "Show me the menu" without a restaurant's name, and "which restaurants are open".
MENU_WORDS = set(
    "show me the a full whole entire complete all menu menus menucard card please pls can could may i we see view want "
    "to give what what's whats is on in open your you let have look at get send dikhao dikha do kya hai food "
    "bhejo batao kaattu kaatu list browse check today today's for now ok okay hi hello genie".split()
)
PLACE = r"\b(?:restaurants|restaurents|resturants|restaurant|resturant|hotels|eateries|places|outlets|food joints)\b"
WHICH_PLACES = re.compile(
    r"\b(?:show|list|which|what|see|view|all|available|open|near|nearby|around|more|other|another|any|give|get|find|tell|browse|"
    r"how many|names?|kaunse|konse|kaun|kaunsa|khule|dikhao|batao|enna|irukku|there)\b"
)
STOCK = re.compile(r"(?:so |and |ok(?:ay)? )?what(?: all| else)? (?:do|can) you (?:have|serve|sell|offer)(?: here| there| today)?|what(?:'s| is) available(?: here| now| today| near me)*")


def directory(text):
    """The user wants to know which restaurants there are, so that they can open a menu."""
    t = clean(text).strip(" .!?")
    p = extract(text)
    if p.query or p.restaurant_name or NEGATED.search(t):
        return False
    words = set(re.findall(r"[a-z']+", t))
    if words & {"menu", "menus", "menucard"}:
        return words <= MENU_WORDS
    if STOCK.fullmatch(t):
        return True
    if re.search(r"\b(?:this|that|same|my|saved|the) (?:restaurant|resturant|places?)\b|\b(?:add|order|change|switch|cancel|remove)\b", t):
        return False
    return bool(re.search(PLACE, t)) and (bool(WHICH_PLACES.search(t)) or len(words) <= 3)


def full(pattern, t):
    return bool(re.fullmatch(pattern, re.sub(r"[.!,]+", " ", t).strip()))


# Placing an order spends money, so approval needs an explicit word. Praise and "ok" do not count.
EXPLICIT = (
    r"yes|yeah|yep|yup|confirm(?:ed)?|haan?|go ahead|do it|proceed|order it|order that|"
    r"send it(?: over| through| in)?|go ahead and (?:place|order|book|confirm) (?:it|that|(?:the |my |this )?order)|go for it|"
    r"place (?:it|(?:(?:the|my|this|that)(?: exact)? )?order)|yes\s+order|book it|kar do|karo|kardo|order kar do|mangwa do"
)
SOFT = (
    r"ok|okay|sure|ji|theek hai|thik hai|please|looks good|sounds (?:good|(?:about )?right)|perfect|great|nice|"
    r"good|cool|fine|awesome|wow|alright|(?:that |it |this )?looks (?:great|nice|perfect|lovely)|amazing|"
    r"wonderful|excellent|lovely|brilliant|fantastic|superb|that's (?:great|good|perfect|nice)"
)
NO = (
    r"(?:(?:no|nope|nah|nahi|nahin|stop|cancel|never ?mind|not (?:now|yet|today|sure(?: yet)?)|(?:maybe |some other time |not now )?later|maybe|hmm+|umm+|wait|rehne do|mat karo|"
    r"thanks|thank you|please|leave it|don't|do not|order it|place it)\s*)+"
)


# Cancelling and clearing cannot be undone, so the whole clause must be the command.
# A keyword inside a longer sentence only gets an explanation.
LEAD = (
    r"(?:(?:please|can you|could you|will you|would you|i want to|i'd like to|i would like to|"
    r"i need to|just|ok|okay|yes|now|no|hey|genie|actually|kindly|so|and)\s+)*"
)
TAIL = r"(?:\s+(?:please|now|for me|thanks|immediately|asap|right away|instead|first))*\s*\??"
THE = r"(?:(?:my|the|this|that|last|latest|current|whole|entire|mera)\s+)*"
CANCEL = rf"cancel {THE}order|{THE}order cancel (?:karo|kar do|kardo)"
CLEAR = (
    rf"(?:clear|empty|reset) {THE}(?:cart|basket|everything|all)|clear|reset|start over|"
    rf"take (?:it |them |everything )?all out|take everything out|"
    rf"(?:remove|delete) (?:everything|all|sab)(?: from {THE}(?:cart|basket))?"
)


def commanded(command, t):
    """The last clause is exactly this command. Earlier clauses may give a reason."""
    last = re.split(r"[,;.!]\s*|\bso\b|\bbut\b", t.rstrip(" .!"))[-1].strip()
    return bool(re.fullmatch(rf"{LEAD}(?:{command}){TAIL}", last))


def in_cart(t):
    """ "Remove one dosa from my cart" is a change, not a wish to see the cart."""
    verb = re.search(r"\b(?:remove|delete|drop|take out|swap|replace|change|make|set|update|increase|decrease|reduce|double|keep|only|just|more|less|fewer|cut|edit|want|need|instead of|kar do|karo|should|bring|lower|raise|modify|bump|off|extra)\b", t)
    return bool(verb and (food_words(t) or re.search(rf"\b(?:\d+|{'|'.join(_UNITS.keys() - {'a'})}|double|it)\b", re.sub(r"\bcart \d+", " ", t))))


def intent(text):
    """Commands that need no food parsing. Returns None for everything else."""
    t = re.sub(r"\s+", " ", clean(text)).rstrip(".! ")
    t = re.sub(r"^(?:(?:ok|okay|fine|alright|cool|great|so|now)[ ,]+)+(?=(?:checkout|check out|preview|review|bill|show|view|where|track|what)\b)", "", t)
    if full(rf"(?:(?:{EXPLICIT}|{SOFT}|now)\b\s*)+", t) and not full(r"(?:please\s*|now\s*)+", t):
        return "yes" if re.search(rf"\b(?:{EXPLICIT})\b", t) else "soft"
    if full(NO, t) and re.match(r"(?:(?:hmm+|umm+|maybe|ok|okay) )*(?:no|nah|stop|cancel|never|wait|rehne|mat|leave|don't|do not|later)", t):  # fmt: skip
        return "no"
    if commanded(CANCEL, t):
        return "cancel_order"
    if re.search(r"\bcancel", t) and re.search(r"\border\b", t):
        return "cancel_help"
    if full(r"(?:hi|hello|hey|hii+|yo|hiya|namaste|vanakkam|(?:good )?morning|gm|good (?:afternoon|evening)|help|genie|there|again|(?:i'm|im|i am) back|\s)+", t):  # fmt: skip
        return "greet"
    if full(r"(?:thanks|thank you|thx|shukriya|dhanyavaad|so much|a lot|genie|\s)+", t):
        return "thanks"
    if re.search(r"\b(?:my usual|the usual|my regular|repeat (?:my |the )?(?:last )?order|reorder|same as last time|(?:same (?:thing|one|order|food|dish)?|what) ?(?:as |that |which )?i (?:had|got|ordered|ate) last time|wahi wala)\b", t):  # fmt: skip
        return "usual"
    if re.search(r"\b(?:track|status|when will my (?:order|food)|where(?:'s| is) my (?:order|food)|order kahan|kahan (?:hai|pahuncha))\b", t):  # fmt: skip
        return "track"
    if commanded(CLEAR, t):
        return "clear"
    if full(r"(?:please\s*)?(?:preview|checkout|check out|(?:review|check) (?:my |the |this )?order(?: now)?|bill)(?: please)?", t):  # fmt: skip
        return "preview"
    if re.search(r"\b(?:cart|basket)\b", t) and not re.search(r"\b(?:add|put)\b", t) and not in_cart(t):
        return "cart"
    if re.match(r"what (?:have i|did i) (?:selected?|added?|pick(?:ed)?|chosen?|choose|put in)\b", t):
        return "cart"
    if full(r"(?:what(?:'s| is) )?(?:the |my )?total\??|kitna hua\??", t):
        return "cart"
    return None


# Verbs that change a cart or an order.
UNDO = r"cancel(?:ling)?|clear|empty|reset|remov(?:e|ing)|delet(?:e|ing)|drop|take out|swap|replace|change|hatao?|nikalo?"
ACT = UNDO + (
    r"|add|put|include|order|place|buy|get|give|bring|send|make|double|increase|decrease|reduce|"
    r"confirm|book|pay|proceed|reorder|repeat|checkout|deliver|save|remember"
)
NOT = (
    r"(?:don'?t|do not|never|not|no need to|need not|needn'?t|shouldn'?t|should not|didn'?t|did not|"
    r"won'?t|will not|wouldn'?t|mustn'?t|must not|can'?t|cannot|stop|avoid|without)"
)
NEGATED = re.compile(
    rf"\b{NOT}(?:\s+(?:you|please|want|wanna|ever|even|just|i|we|to|me|going|gonna|be|asking|ask))*\s+(?:{ACT}|adding|ordering|placing|changing|swapping|clearing)\b"
    rf"|\b(?:don'?t|do not|never)(?!\s+(?:eat|like|have|worry))(?:\s+[a-z']+){{1,3}}\s+(?:{ACT}|adding)\b"
    r"|\bno more\b(?! than)|\b(?:not|never|n't) be (?:removed|cancelled|canceled|cleared|changed|swapped|added|ordered)\b"
    r"|^(?:please )?(?:keep|leave) (?:the|my|it|that)\b(?!.*\b(?:under|below|within|less|max|and)\b)"
    rf"|\b(?:mat|na)\s+(?:{ACT}|karo|kar)\b|\b(?:{ACT})\s+(?:mat|nahi)\b"
)
QUESTION = re.compile(
    r"^(?:(?:so|and|but|hey|hi|genie|ok|okay|wait|sorry)[ ,]+)*"
    r"(?:how (?!about|much|many)|why|when|what if|what happens|what would|if i|if we|should|"
    r"is (?!there)|are (?!there)|was|were|does|did|do i|do we|am i|will (?!you)|would (?!you|like)|"
    rf"(?:can|could|may) (?:i|we) (?:still |also |just )?(?:{UNDO})|"
    r"(?:tell|show) me how|tell me about|i wonder|wondering|explain|i want to know)"
)
REQUEST = (
    r"^(?:please |ok |okay )*(?:can|could|will|would) you\b|^please\b|\bplease\s*\?*$"
)


def question(text):
    """True for a question about an action or a dish. "Can you remove it?" is a request."""
    t = clean(text)
    if QUESTION.search(t):
        return True
    return bool(
        t.endswith("?")
        and re.search(rf"\b(?:{UNDO})\b", t)
        and not re.search(REQUEST, t)
        and not re.match(r"(?:what|how) about\b", t)
    )


HANDS_OFF = re.compile(
    rf"\b{NOT}(?:\s+(?:you|please|want|to|even|just))*\s+(?:add|put|order|buy|place|include|get)(?:ing)?\s+"
    r"(?:(?:anything|nothing|any food|stuff|things)(?: else)?(?: (?:in|into|to|on) (?:my|the) (?:cart|basket))?"
    r"|(?:it |that |this |them )?(?:in|into|to|on) (?:my|the) (?:cart|basket))"
    r"(?:\s+(?:yet|now|for now|right now|please|today))*\s*(?=$|[,.;:!?]|\b(?:but|just|and|only|i)\b)"
)


def looking(text):
    """ "Don't put anything in my cart, just suggest something": the whole turn only looks.

    A later "add idli" or "make it two" is a clear instruction, so it still counts.
    """
    t = clean(text)
    m = HANDS_OFF.search(t)
    rest = t[: m.start()] + " " + t[m.end() :] if m else ""
    return bool(m) and not re.search(
        rf"\b(?:{UNDO}|add|put|include|order|buy|make|double)\b", rest
    )


def only_ingredients(t):
    words = [w for w in re.findall(r"[a-z]+", t) if w not in {"any", "the", "me", "to", "it", "in", "and", "or", "extra"}]  # fmt: skip
    return bool(words) and all(
        normalize(w) in ALLERGENS or w.removesuffix("s") in UNVERIFIABLE for w in words
    )


def affirmative(text):
    """Drop clauses that say what not to do. Returns "" when nothing else was asked.

    "Don't remove the dosa, make it two" keeps "make it two". An unclear remainder such as
    "don't swap, remove or clear it" is dropped too, because doing nothing is the safe reading.
    """
    t = re.sub(
        r"\b(?:don'?t|do not|never) (?:forget|hesitate) to\b", "please", clean(text)
    )
    if not NEGATED.search(t):
        return text if t == clean(text) else t
    parts = re.split(r"(\s*(?:,(?!\d{3}\b)|;|[!?]|\.(?!\d)|\bbut\b|\binstead\b|\bjust\b)\s*)", t)  # fmt: skip
    kept, blocked, contrast = [], False, True
    for k, part in enumerate(parts):
        if k % 2:
            contrast = contrast or part.strip() != ","
            continue
        if not part.strip():
            continue
        m = NEGATED.search(part)
        if m:
            rest = part[m.end() :]
            if only_ingredients(rest):  # "don't add peanuts" is a limit, not a command.
                kept.append(part[: m.start()] + " without " + rest)
            else:
                blocked = True
                contrast = False
                head = part[: m.start()].strip()
                if re.search(rf"\b(?:{ACT})\b", head):
                    return ""  # Mixed in one clause. Ask rather than guess.
        elif (
            blocked
            and not contrast
            and re.search(rf"\b(?:{UNDO})\b", part)
            and not re.match(r"\s*(?:swap|replace|change)\b.*\b(?:for|with|to)\b", part)
        ):
            continue
        else:
            kept.append(part)
    words = re.findall(r"[a-z0-9]+", " ".join(kept))
    filler = {"d", "id", "would", "rather", "no", "please", "ok", "okay", "wait", "hey", "hi", "genie", "yes", "actually", "sorry", "i", "said", "thanks"}  # fmt: skip
    return (
        ""
        if not set(words) - filler
        else re.sub(r"\s+", " ", ", ".join(x.strip() for x in kept))
    )


_WHO = {"me": "I am", "him": "he is", "her": "she is", "them": "they are"}
_ILL = r"(?:(?:feel|very|really|so|super|a|an|some|bad|badly|get|break|out|in|into|like|to) )*(?:sick|ill|unwell|allergic|rash(?:es)?|hives|itch(?:y|ing)?|reactions?|allerg(?:y|ies)|swell(?:ing)?|vomit(?:ing)?|throw up|stomach ?aches?|anaphyla[a-z]+)"
_THROAT = re.compile(r"\bmy (?:throat|lips?|tongue|face|mouth|skin) (?:[a-z]+ ){1,4}(?:from|with|after|if i (?:eat|have)|when(?:ever)? i (?:eat|have)|because of) (?:any |eating )?((?:tree )?[a-z]+)\b", re.I)
_CELIAC = re.compile(r"\b(?:i have|i've got|i am|i'm|i suffer from)(?: a)? (?:celiacs?|coeliacs?)(?: disease)?\b", re.I)
_ALLERGEN = r"((?:tree )?[a-z]+)"
CAUSE = re.compile(rf"\b{_ALLERGEN} (?:products? |always |really |just |usually )*(?:(?:makes?|gives?|causes?|sends?) (me|him|her|them|my [a-z]+) {_ILL}|(?:can |could |will |would )?kills? (me|him|her|them|my [a-z]+))\b", re.I)
TRIGGER = re.compile(rf"\b{_ALLERGEN}\b[^.;!?]{{0,30}}? (?:triggers?|sets off|flares up) my allerg(?:y|ies)\b", re.I)
BANNED = re.compile(rf"\b{_ALLERGEN} (?:is|are) (?:a |an |strictly |completely |totally )*(?:no[- ]?go|off[- ]limits|dangerous|poison|harmful|not (?:safe|allowed|ok|okay)) for (me|him|her|them|my [a-z]+)\b", re.I)
EFFECT = re.compile(rf"\b(i|he|she|they|my [a-z]+) (?:always |really |usually |can |will |would )*(?:(?:gets?|have|has|feels?|breaks?) {_ILL}|reacts?(?: very)?(?: badly)?) (?:from|to|with|after|by|if i (?:eat|have)|when(?:ever)? i (?:eat|have))(?: (?:eating|having|any))? {_ALLERGEN}\b", re.I)
LISTED = re.compile(r"(?<!no )(?<!not )\b(?:my |i have |known )*allerg(?:y|ies|ens?)\s*(?:is|are|include|to|:|-|=)+\s+(?!no\b|none|nothing|nil|na\b)(?=[a-z])|\bi(?:'m| am) (?:very |badly |really |severely |deathly |highly |super |quite )+allergic to\b", re.I)
PAIRED = re.compile(r"\b(?:i have|i've|i've got|i got|having) (?:an? )?(?:bad |severe |serious |strong )*((?:(?:tree )?[a-z]+(?: ?, ?(?:and )?| and | & ))+(?:tree )?[a-z]+) allerg(?:y|ies)\b", re.I)


def plainly(text):
    """Rewrite the many ways of saying "I'm allergic to X" as that sentence.

    "Dairy makes me sick" and "I break out in hives from peanuts" are the same fact, and missing
    it is the worst mistake this app can make. Only words that name an allergen count.
    """

    def cause(m):
        who_ = (m[2] or m[3]).lower()
        return f"{_WHO.get(who_, who_ + ' is')} allergic to {m[1]}" if normalize(m[1]) in ALLERGENS else m[0]

    def banned(m):
        return f"{_WHO.get(m[2].lower(), m[2] + ' is')} allergic to {m[1]}" if normalize(m[1]) in ALLERGENS else m[0]

    def effect(m):
        subject = {"i": "I am", "they": "they are"}.get(m[1].lower(), m[1] + " is")
        return f"{subject} allergic to {m[2]}" if normalize(m[2]) in ALLERGENS else m[0]

    def paired(m):
        named = re.split(r"\s*(?:,|&|\band\b)\s*", m[1].lower())
        return f"I am allergic to {m[1]}" if all(normalize(w) in ALLERGENS for w in named if w) else m[0]

    text = text.replace("’", "'")
    text = _CELIAC.sub("I am allergic to gluten", text)
    text = TRIGGER.sub(lambda m: f"I am allergic to {m[1]}" if normalize(m[1]) in ALLERGENS else m[0], text)
    text = _THROAT.sub(lambda m: f"I am allergic to {m[1]}" if normalize(m[1]) in ALLERGENS else m[0], text)
    text = PAIRED.sub(paired, LISTED.sub("I am allergic to ", text))
    return EFFECT.sub(effect, CAUSE.sub(cause, BANNED.sub(banned, text)))


def allergies(text):
    """Allergies stated as a fact. Returns (labels, the text without those statements)."""
    t = clean(text)
    if not re.search(r"\ballerg|\bintoleran", t):
        return [], text
    p = Plan()
    rest = t
    for m in re.finditer(r"\ballerg(?:ic|y) to .*$", t):
        exclusions(m[0], p)
    for m in re.finditer(r"\b(?:tree nut|[a-z]+)(?:s?(?: se)? allergy|s? intoleran(?:t|ce))\b", t):  # fmt: skip
        exclusions(m[0], p)
    bare = r"\b(?:i'm|i am|im) (?:[a-z]+ly |very )?allergic\b(?: to (?:it|that|this|them|those|these|all of (?:it|them))\b)?(?! to)"
    if re.search(bare, t):  # "No peanuts, I'm allergic."
        rest = re.sub(bare, " ", t)
        exclusions(rest, p)
        p.unverifiable.clear()
        if not p.exclude:  # "Dairy is a problem, I'm allergic." It names what it is about.
            p.exclude = [a for a in map(normalize, re.findall(r"tree nuts?|[a-z]+", rest)) if a in ALLERGENS]
    rest = exclusions(rest, Plan())
    return sorted(set(p.exclude)), rest


# "Only veg today" is meant for the whole conversation. "A veg dish" describes one dish.
VEGAN = re.compile(r"\bvegan\b")
FIRM = re.compile(
    r"\bvegan here\b|\bi(?:'m| am) (?:a |an )?(?:pure |strict |strictly )?(?:veg|vegetarian|jain|vegan)\b|\b(?:only|just|strictly) (?:veg|vegetarian|jain)\b(?! [a-z]*(?:biryani|dosa|rice|noodles))|"
    r"\b(?:veg|vegetarian|jain) only\b|\b(?:no|not|nothing) (?:too )?spicy(?: food)?(?: for me)?(?: today| tonight| please)*$|\bmild (?:food |only )?(?:today|tonight)\b"
)


# Words that ask Genie to put something in the cart, as opposed to looking around.
BUY = r"\b(?:order|add|get|give|bring|send|buy|want|need|like|have|take|put|include|mangwa|mangao|chahiye|please)\b"


def choosing(text):
    """True when several restaurants could answer, so the user should pick from cards.

    "Dosa" or "something spicy under 300" is a choice. "Order a dosa", "dosa for two" and
    "surprise me" say enough to fill the cart.
    """
    p, t = extract(text), clean(text)
    if p.clarify or p.surprise or p.restaurant_name or p.counted:
        return False
    if split_dishes(text)[0] == "and":
        return False
    if p.sort != "rating":  # "Fastest dosa, please" asks which one that is.
        t = re.sub(r"\bplease\b", " ", t)
    return not (p.query and re.search(BUY, t))


def browsing(text):
    return choosing(text) or bool(
        re.match(
            r"(?:please |just |can you |could you )*(?:tell me (?:what|which|some)|show|find|list|suggest|browse|recommend|what|which|"
            r"any|do you have|is there|are there|how much|options?|menu|kya|dikhao)\b",
            clean(text),
        )
        or re.search(r"\b(?:options|dikhao|menu|recommendations?)\b", clean(text))
    )


# People. "For mom" and "my son is allergic to milk" are about someone other than the user.

RELATIONS = {
    "mom": "Mom", "mum": "Mom", "mummy": "Mom", "mother": "Mom", "amma": "Mom", "maa": "Mom",
    "dad": "Dad", "daddy": "Dad", "father": "Dad", "papa": "Dad", "appa": "Dad",
    "wife": "Wife", "husband": "Husband", "partner": "Partner", "girlfriend": "Girlfriend",
    "boyfriend": "Boyfriend", "son": "Son", "daughter": "Daughter", "kid": "Kid",
    "child": "Kid", "brother": "Brother", "bhai": "Brother", "sister": "Sister",
    "didi": "Sister", "grandma": "Grandma", "grandmother": "Grandma", "grandpa": "Grandpa",
    "grandfather": "Grandpa", "uncle": "Uncle", "aunt": "Aunt", "aunty": "Aunt",
    "cousin": "Cousin", "roommate": "Roommate", "flatmate": "Roommate", "boss": "Boss",
    "colleague": "Colleague", "neighbour": "Neighbour", "neighbor": "Neighbour",
    "friend": "Friend",
}  # fmt: skip
SELF = {"me", "myself"}
UNNAMED = (
    r"(?:someone|somebody|anyone|another person|other person)(?: else)?|a guest|guest"
)
NOT_NAMES = (
    {w for c in [*cities, *places.CITY_ALIASES] for w in c.lower().split()}
    | {w for group in places.AREAS.values() for a in group for w in a.lower().split()}
    | {w for n in NAMES for w in n.split()}
    | VOCAB | SIZES | set(NUMBERS) | set(SPELLINGS) | ALLERGENS
    | set(
        "the a an my our your his her their this that these those it him them us tonight today "
        "tomorrow now later lunch dinner breakfast brunch snack snacks supper tea party office "
        "work home delivery pickup sure free less under more dessert desserts monday tuesday "
        "wednesday thursday friday saturday sunday christmas diwali eid holi navratri both all "
        "everyone everybody family people persons veg vegetarian nonveg non jain chinese indian "
        "north south street healthy seafood food something anything please cart basket order what "
        "how why when where is are i we you he she they cash card upi rs inr example instance".split()
    )
)  # fmt: skip


def known_name(word, saved):
    return next((n for n in saved if n.lower() == word.lower()), None)


def who(phrase, saved):
    """One person from "my friend Rahul", "mom", "Rahul" or "me". None if it is not a person."""
    words = re.findall(r"[^\W\d_]+", phrase)
    while words and words[0].lower() in {"my", "our", "a", "the"}:
        words = words[1:]
    if not words:
        return None
    first = words[0].lower()
    if first in SELF:
        return "me"
    if first in RELATIONS:
        if len(words) > 1 and (
            known_name(words[1], saved)
            or words[1][0].isupper()
            and words[1].lower() not in NOT_NAMES
        ):
            return known_name(words[1], saved) or words[1]
        return known_name(first, saved) or RELATIONS[first]
    if found := known_name(first, saved):
        return found
    if words[0][0].isupper() and first not in NOT_NAMES:
        return words[0]
    return None


_PERSON = r"(?:(?:[Mm]y|[Oo]ur|a|the) )?[^\W\d_]+(?: [A-Z][a-z]+)?"


def eaters(text, saved):
    """(names, rest) for "dosa for me and my mom". names is None when nobody is named."""
    m = re.search(rf"\bfor ({UNNAMED})\b", text, re.I)
    if m:
        return ["Guest"], tidy(text[: m.start()] + " " + text[m.end() :])
    for m in re.finditer(r"\b[Ff]or ", text):
        names, end = [], m.end()
        while step := re.match(_PERSON, text[end:]):
            phrase = step[0]
            name = who(phrase, saved)
            if not name:
                break
            # Give back a trailing word that was not part of the name.
            words = phrase.split()
            while len(words) > 1 and who(" ".join(words[:-1]), saved) == name:
                words.pop()
            end += len(" ".join(words))
            names.append(name)
            joined = re.match(r"\s*(?:,|and|&|aur)\s+(?=\S)", text[end:])
            if not joined or not re.match(_PERSON, text[end + joined.end() :]):
                break
            if not who(re.match(_PERSON, text[end + joined.end() :])[0], saved):
                break
            end += joined.end()
        if names:
            return list(dict.fromkeys(names)), tidy(
                text[: m.start()] + " " + text[end:]
            )
    return None, text


def tidy(t):
    t = re.sub(r"\s+", " ", t).strip(" ,;-.")
    return re.sub(r"^(?:and|so|but|then)\b[ ,]*", "", t, flags=re.I)


def diet_said(t):
    """A diet stated as a fact about a person. The strictest reading wins."""
    if re.search(r"\bjain\b", t):
        return "jain"
    if re.search(r"\beggetarian\b|\beats? (?:only )?eggs?\b", t):
        return "eggetarian"
    if re.search(r"\b(?:no|not|without) (?:any )?(?:meat|nonveg|chicken)\b", t):
        return "veg"
    if re.search(r"\b(?:nonveg|meat|everything|anything)\b", t):
        return "nonveg"
    if re.search(r"\b(?:veg|vegetarian|veggie|vegan|shakahari)\b", t):
        return "veg"


FACT = re.compile(
    r"\b(?:and |but |because |since |as )?((?:(?:[Mm]y|[Oo]ur) )?[^\W\d_]+(?: [A-Z][a-z]+)?)"
    r"(?: who| that| and (?:he|she|they))?(?:'s|’s| is| are| has| have| can'?t| can’t| cannot| can not| doesn'?t| doesn’t| does not| does not| eats| only eats| avoids)\b"
    r"(.*?)(?=[.;!?]|$|,? (?:so|but|and|then|please)\b (?!(?:no|has|is|eats?|can|does|doesn|avoid|allergic|jain|veg|peanut|egg|dairy|milk|gluten|soy|shellfish|nut|tree))|, (?:order|add|get|show|find|make|remove|swap)\b)"
)
PRONOUNS = {"he", "she", "they"}


def facts(text, saved, present=()):
    """Diets and allergies stated about other people.

    Returns ([(name, diet, allergens)], unverifiable, rest). The name is None when "he" or
    "she" could be anyone.
    """
    found, unknown, rest = [], [], text
    for m in FACT.finditer(text):
        subject = m[1].split()
        name = who(m[1], saved) if subject[0].lower() not in PRONOUNS else None
        if not name and subject[0].lower() not in PRONOUNS:
            continue
        if name == "me":
            continue
        body = clean(m[0][m[0].lower().index(m[1].lower()) + len(m[1]) :])
        body = re.sub(
            r"\b(?:doesn't|does not|avoids?)(?: (?:eat|like|have|want))?\b", "no", body
        )
        body = re.sub(r"\b(?:can't|cannot|can not) (?:eat|have)\b", "no", body)
        p = Plan()
        exclusions(body, p)
        diet = diet_said(body)
        if "vegan" in body:
            p.exclude += ["dairy", "egg"]
        if not (diet or p.exclude or p.unverifiable):
            continue
        if not name:
            others = [n for n in present if n != "me"]
            name = others[0] if len(others) == 1 else None
        unknown += [u for u in p.unverifiable if u not in {"meat"}]
        found.append((name, diet, sorted(set(p.exclude))))
        rest = rest.replace(m[0], " ")
    return found, unknown, tidy(re.sub(r"\s+([.,;!?])", r"\1", rest)).strip(" ,.;!?")


def answer(text):
    """Read the reply to "what does Mom eat?". Returns (diet, allergens, same) or None."""
    t = clean(text).rstrip(".! ")
    same = bool(re.search(r"\bsame as (?:me|mine|my)\b|\blike me\b", t))
    p = Plan()
    left = exclusions(t, p)
    diet = diet_said(t)
    if p.unverifiable or p.avoid and not diet:
        return None
    left = re.sub(
        r"\b(?:jain|eggetarian|nonveg|veg|vegetarian|vegan|veggie|shakahari|meat|everything|anything|"
        r"eats?|eat|same as (?:me|mine|my)|like me|no|none|nope|nothing|nahi|not|any|allerg(?:y|ies|ic|ens)|"
        r"restrictions?|limits?|preferences?|and|but|with|only|just|they|he|she|is|are|has|have|to|it|a|"
        r"egg|chicken|pure|fine|ok|okay|yes|that|i|know|of|as|far)\b|[,.;]", " ", left)  # fmt: skip
    if left.strip():
        return None
    said_none = re.search(r"\b(?:no|none|nope|nothing|nahi)\b", t)
    if not (diet or p.exclude or same or said_none):
        return None
    if "vegan" in t:
        p.exclude += ["dairy", "egg"]
    return diet, sorted(set(p.exclude)), same


# Places.

MOVE = (
    r"(?:deliver(?:ed)?(?: (?:it|this|that|food|here))? (?:to|at)|"
    r"(?:send|bring) (?:it|this|that) to|"
    r"(?:change|set|update|switch|move|shift)(?: (?:my|the))?(?: (?:delivery|current))? (?:location|address|city|place|area)(?: (?:to|as))?|"
    r"my (?:(?:new|current|delivery) )*(?:location|address|city|area) is(?: now)?|"
    r"i(?:'m| am| am now|'m now)(?: (?:now|currently|staying|sitting|at present))* (?:in|at|near)|"
    r"^(?:but |so |and )?now (?:in|at)(?= [a-z]+\b)|"
    r"i(?:'ve| have)? (?:just )?(?:moved|shifted|reached|come|gone) (?:to|in)|"
    r"(?:take me|go|going|switch|i'm|i am) back (?:to|in)|"
    r"i (?:live|stay|work) (?:in|at|near))"
)
NO_MOVE = (
    rf"\b(?:{NOT}|if|when|do you|does twiggy|did you|will you|would you)\b[^,.;]*$"
)


def destination(text, saved):
    """("move", place, label, rest), ("unknown", words, "", rest) or None."""
    m = re.search(rf"\b{MOVE}\b\s*", text.replace("’", "'"), re.I)
    if not m or re.search(NO_MOVE, text[: m.start()], re.I):
        return None
    tail = re.match(
        r".*?(?=[;!?]|\.(?!\d)|$|(?:,| and| then| but| so)(?: and| then| so)? (?:order|add|get|show|find|i|please|give|make|send|what|which|any|suggest|pick|dinner|lunch|breakfast|snacks?)\b)",
        text[m.end() :],
    )[0]
    rest = tidy(text[: m.start()] + " " + text[m.end() + len(tail) :])
    low = re.sub(r"^(?:my|the)\s+", "", tail.strip().lower())
    label = next((s for s in saved if re.fullmatch(rf"{re.escape(s.lower())}(?: address| please| now| instead)*", low)), None)  # fmt: skip
    if label:
        return "move", None, label, rest
    spot = places.mentioned(tail)
    if spot:
        return "move", spot, tidy(tail), rest
    setting = re.search(r"location|address|city|deliver|area|place", m[0], re.I)
    return ("unknown", tidy(tail), "", rest) if setting else None


def elsewhere(text, city):
    """A served city named in a food request that is not the delivery city."""
    m = re.search(r"\b(?:in|near|around|to) ([a-z ,]+)", clean(text))
    spot = places.mentioned(m[1]) if m else None
    return spot if spot and spot[0] != city else None


# Carts.

ORDINAL = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4, "fifth": 5, "5th": 5}  # fmt: skip
_JOIN = r"(?:\b(?:in|into|to|from|of|for|on|with|using)\s+)?(?:\b(?:my|the)\s+)?"
CART_N = re.compile(
    rf"{_JOIN}\b(?:(?:cart|basket)\s*(?:no\.?\s*|number\s*|#\s*)?(\d+|{'|'.join(k for k, v in NUMBERS.items() if v < 6 and k not in ('char', 'teen', 'ek'))})|({'|'.join(ORDINAL)}) (?:cart|basket))\b",
    re.I,
)
CART_NEW = re.compile(
    rf"{_JOIN}\b(?:an? )?(?:new|another|separate|different|fresh) (?:cart|basket)\b",
    re.I,
)


def cart_named(text):
    """(number, "new" or None, rest) for "add idli to cart 2" or "start a new cart"."""
    if m := CART_NEW.search(text):
        return "new", tidy(text[: m.start()] + " " + text[m.end() :])
    whole = re.search(r"\bmake (?:my|the) cart (?:\d+|[a-z]+) ([a-z]+)", text, re.I)
    if whole and singular(whole[1].lower()) in VOCAB:
        return None, text  # "Make my cart 3 dosas" is about dosas and not about cart 3.
    if m := CART_N.search(text):
        word = (m[1] or m[2]).lower()
        n = int(word) if word.isdecimal() else ORDINAL.get(word) or NUMBERS[word]
        return n, tidy(text[: m.start()] + " " + text[m.end() :])
    return None, text


OPEN = r"(?:(?:please|can you|could you|show|open|view|see|check|go|switch|back|use|select|start|create|make|me|to|now|what's|what is|let's|i want|a)\s*)*"
BUY_CART = (
    r"(?:(?:please|can you|could you|now|i want to|i'd like to|let's|just|ok|okay)\s+)*"
    r"(?:place|order|check ?out|review|pay|proceed|buy|book|confirm|finish)(?: (?:the|my|an|this|that|with|for|to|order|payment|checkout|pay|and))*(?: (?:please|now))*"
)
PAYMENTS = {
    "upi": r"upi|gpay|google pay|phonepe|paytm|bhim",
    "card": r"(?:credit |debit )?card",
    "cod": r"cash(?: on delivery)?|cod",
}


GROUP = (
    LEAD
    + r"(?:(?:start|create|make|open|begin|set up|do|place|i want|we want)\s+)?(?:an?\s+|the\s+|my\s+)*"
    r"(?:group (?:order|cart)|order (?:together )?with (?:my |our )?friends"
    r"|(?:invite|add) (?:my |our |some )?friends"
    r"|share (?:my |the |this )?(?:cart|order)(?: with (?:my |our )?friends)?"
    r"|(?:doston|dosto|friends) ke saath order(?: karo| karna hai)?)"
)
NO_LIMIT = (
    r"(?:please )?(?:no|remove|forget|ignore|drop|lift)(?: the| my| that)?(?: price| budget| spending)? "
    r"(?:limit|budget|cap)(?: please| now)?"
)


def paying(text):
    """The payment method named in the text, when paying is what it is about."""
    t = clean(text)
    for method, words in PAYMENTS.items():
        if re.search(rf"\b(?:pay|payment|paying|by|via|use|using|with)\b.*\b(?:{words})\b", t) or full(rf"(?:{words})(?: please)?", t):  # fmt: skip
            return method
