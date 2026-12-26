"""How many portions a message asks for when it changes a dish that is already chosen.

"From two to one", "just one dosa", "one less" and "by one" name a new amount in different ways.
A cart and a placed order read them here, so the same words mean the same in both.
"""

import re

import nlu

WORDS = {k: v for k, v in {**nlu.NUMBERS, **nlu._UNITS}.items() if k not in ("a", "das", "char", "teen")} | {"single": 1, "zero": 0, "none": 0}
UNIT = r"portions?|plates?|pieces?|pcs?|servings?|orders?|quantity|qty|numbers?|nos?"
# What may follow a number that counts dishes. "Two spoons" and "one friend" don't.
AFTER = set(
    "of more less fewer extra instead in from to for with not only just please now and or but by than rather total "
    "mild spicy hot crispy the my that this it them each then so kar karo kardo hi bas thanks as at on mein me se ki ka "
    "actually again overall altogether max maximum enough is was were i we no yes if can will should".split()
)
LIMIT = re.compile(
    r"(?:₹|\brs\.?|\binr)\s*\d+|\b(?:under|below|within|up ?to(?= ?(?:₹|rs|\d{2}))|less than|more than|budget(?: of)?|max(?:imum)?(?: of)?|cart|basket)\s*(?:₹|rs\.?|inr)?\s*\d+"
    r"|\b\d+(?:\.\d+)?\s*(?:-\s*)?(?:min(?:ute)?s?|hours?|hrs?|rs|rupees|bucks|inr|people|persons?|guests?|am|pm|stars?|%)\b|\b\d{3,}\b"
)
N = r"(\d+)"
GAP = r"(?: [a-z'()]+){0,4}?"
LESS = r"(?:less|fewer)(?! (?:spicy|spice|oily|oil|salty|salt|sweet|sugar|chilli|masala|than)\b)"
MORE = r"(?:more|extra)(?! (?:spicy|spice|oily|oil|salty|salt|sweet|sugar|chilli|masala|crispy|mild|hot|than)\b)"
DOWN = r"\b(?:reduc\w+|decreas\w+|lower|cut|drop|remove|delete|less|fewer|down|minus|kam|take)\b"


def plain(t):
    """The message with its counts as digits, and without prices, minutes and restaurant names."""
    t = nlu.clean(t)
    for name in nlu.NAMES:
        t = t.replace(name, " ")
    t = LIMIT.sub(" ", t).replace(":", " to ")
    t = re.sub(r"\bx ?(?=\d{1,2}\b)", " ", t)
    t = re.sub(r"\b(?:this|that|which|other|good|nice|the (?!(?:just|only|single)\b)[a-z]+|cheaper|spicier|milder|first|second|third|last) one\b", " ", t)
    t = re.sub(r"\b(?:a |the )?couple(?: of)?\b", "2 ", t)
    t = re.sub(r"\b(?:a )?dozen\b", "12", t)
    t = re.sub(r"\b(\d+|" + "|".join(WORDS) + r")\b", lambda m: m[1] if m[1].isdigit() else str(WORDS[m[1]]), t)
    t = re.sub(r"\bdo(?= (?:plates?|[a-z]+))(?= (\w+))", lambda m: "2" if counts(m[1]) == "dish" else m[0], t)
    t = re.sub(r"\ba (?=\d)", "", t)
    t = re.sub(r"[^\w\s'()]", " ", t)
    t = re.sub(r"\b\d+(?= ([a-z'][a-z' ]*))", lambda m: m[0] if counted(m[1].split()) else " ", t)
    return re.sub(r"\s+", " ", t).strip()


def counts(word):
    w = nlu.singular(word)
    if w in nlu.VOCAB or word in nlu.SIZES or re.fullmatch(UNIT, word):
        return "dish"
    return "word" if word in AFTER else ""


def counted(words):
    """ "One tasty dosa" counts dosas. "Two spoons with my dosa" doesn't."""
    if counts(words[0]):
        return True
    near = [counts(w) for w in words[:4]]
    return "dish" in near and "word" not in near[: near.index("dish")]


class Amount:
    """A new number of portions ("set"), or a step up or down from the present one."""

    def __init__(self, how, n, was=0):
        self.how, self.n, self.was = how, n, was  # was: "from two to one" also says which line.

    def of(self, had):
        n = {"set": self.n, "more": had + self.n, "less": had - self.n, "times": had * self.n, "half": had // 2}[self.how]
        return max(0, n)


def read(text):
    """The Amount a message asks for, or None when it names none."""
    t = plain(text)

    def find(pattern):
        m = re.search(pattern, t)
        return m and [int(g) for g in m.groups() if g]

    if hit := find(rf"\bfrom {N}{GAP} (?:down |up )?(?:to|into)(?: (?:just|only|a|the|be))* {N}\b"):
        return Amount("set", hit[1], hit[0])
    if hit := find(rf"\b{N}{GAP} (?:instead of|rather than|(?:and )?not){GAP} {N}\b"):
        return Amount("set", hit[0], hit[1])
    if hit := find(rf"\b(?:instead of|rather than|not){GAP} {N}{GAP} {N}\b"):
        return Amount("set", hit[1], hit[0])
    if hit := find(rf"\b(?:all|everything){GAP} (?:but|except)(?: for)?(?: just| only| the)* {N}\b"):
        return Amount("set", hit[0])
    if hit := find(rf"\bby {N}\b"):
        return Amount("less" if re.search(DOWN, t) else "more", hit[0])
    if hit := find(rf"\b(?:to|into)(?: (?:just|only|exactly|be|have|the|a))* {N}\b"):
        return Amount("set", hit[0])
    if hit := find(rf"\btake{GAP} {N}{GAP} (?:off|out|away)\b"):
        return Amount("less", hit[0])
    if re.search(r"\bto (?:just |only )*an? (?!bit|little)[a-z]", t):
        return Amount("set", 1)
    if hit := find(rf"\b{N}{GAP} {LESS}|\b{LESS} {N}\b"):
        return Amount("less", hit[0])
    if hit := find(rf"\b{N}{GAP} {MORE}|\b{MORE} {N}\b|\b(?:another|aur) {N}\b|\b{N} aur\b"):
        return Amount("more", hit[0])
    if re.search(r"\banother\b(?! (?:restaurant|place|cart|order|time|day|address))", t):
        return Amount("more", 1)
    if hit := find(rf"\b(?:only|just|keep|exactly)(?: (?:just|only|the|have|want|need|a))* {N}\b"):
        return Amount("set", hit[0])
    if hit := find(rf"\b(?:remove|delete|drop|take (?:out|off|away)|minus|cancel|cut)(?: (?:out|the|my|just|only))* {N}\b"):
        return Amount("less", hit[0])
    if hit := find(rf"\b(?:add|include|put|order|get){GAP} {N}\b"):
        return Amount("more", hit[0])
    if hit := find(rf"\b(?:swap|replace|exchange)\b.* (?:for|with|by) {N}\b"):
        return Amount("set", hit[0])
    if re.search(r"\b(?:double|twice)\b", t):
        return Amount("times", 2)
    if re.search(r"\btriple\b", t):
        return Amount("times", 3)
    if re.search(r"\b(?:halve|half)\b", t):
        return Amount("half", 2)
    if hit := find(rf"\b(?:make|set|want|need|have|quantity|qty|increase|decrease|reduce|lower|raise)\b(?:(?! (?:make|set|want|need)\b) [a-z'()]+)*? {N}\b"):
        return Amount("set", hit[0])
    if not re.search(r"\b(?:change|edit|update|modify)\b", t) and len(found := re.findall(r"\b\d+\b", t)) == 1:
        return Amount("set", int(found[0]))
    return None


def split(text):
    """(old, new) for a message that puts one dish in the place of another, else None."""
    t = re.sub(r"\s+", " ", text)
    if m := re.search(r"^(?P<new>.*?)\b(?:instead of|rather than|in place of)\b(?P<old>.*)$", t):
        return m["old"], m["new"]
    if m := re.search(r"\b(?:swap|replace|exchange)\b(?P<old>.*?)\b(?:for|with|to|by)\b(?P<new>.*)$", t):
        return m["old"], m["new"]
    if m := re.search(r"\b(?:change|switch|update|edit|modify|convert|turn)\b(?P<old>.*?)\b(?:to|into|for|with)\b(?P<new>.*)$", t):
        return m["old"], m["new"]
    return None


def names(text):
    """The dish words of a text, with a size also when it stands alone ("to the large one")."""
    words = nlu.food_words(text)
    return words + [w for w in re.findall(r"[a-z]+", text) if w in nlu.SIZES and w not in words]


def count(text):
    """A number that is said outright. "An idli" is no count: it often means the dish."""
    m = re.search(r"\b\d+\b", plain(text))
    return int(m[0]) if m else 0
