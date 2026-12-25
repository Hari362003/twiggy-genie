"""Where food goes. Known areas give a delivery point without an outside map service.

Coordinates are approximate centres. They set the travel time, never an exact address.
"""

import math
import re

from domain import CITY_ALIASES, cities

AREAS = {
    "Bengaluru": {
        "Koramangala": (12.9352, 77.6245), "Indiranagar": (12.9784, 77.6408),
        "Whitefield": (12.9698, 77.7500), "Jayanagar": (12.9250, 77.5938),
        "HSR Layout": (12.9121, 77.6446), "MG Road": (12.9756, 77.6068),
        "Electronic City": (12.8452, 77.6602), "Hebbal": (13.0354, 77.5988),
        "Marathahalli": (12.9592, 77.6974), "Malleshwaram": (13.0031, 77.5643),
    },
    "Mumbai": {
        "Andheri": (19.1136, 72.8697), "Bandra": (19.0596, 72.8295),
        "Powai": (19.1176, 72.9060), "Dadar": (19.0178, 72.8478),
        "Colaba": (18.9067, 72.8147), "Borivali": (19.2307, 72.8567),
        "Juhu": (19.1075, 72.8263), "Lower Parel": (18.9977, 72.8376),
    },
    "Delhi": {
        "Connaught Place": (28.6315, 77.2167), "Hauz Khas": (28.5494, 77.2001),
        "Karol Bagh": (28.6514, 77.1907), "Saket": (28.5245, 77.2066),
        "Dwarka": (28.5921, 77.0460), "Rohini": (28.7495, 77.0565),
        "Lajpat Nagar": (28.5677, 77.2433), "Vasant Kunj": (28.5200, 77.1587),
    },
    "Hyderabad": {
        "Banjara Hills": (17.4156, 78.4347), "Gachibowli": (17.4401, 78.3489),
        "Hitech City": (17.4435, 78.3772), "Secunderabad": (17.4399, 78.4983),
        "Kukatpally": (17.4849, 78.4138), "Charminar": (17.3616, 78.4747),
        "Madhapur": (17.4483, 78.3915), "Begumpet": (17.4447, 78.4664),
    },
    "Chennai": {
        "T Nagar": (13.0418, 80.2341), "Adyar": (13.0012, 80.2565),
        "Velachery": (12.9815, 80.2180), "Anna Nagar": (13.0850, 80.2101),
        "Mylapore": (13.0368, 80.2676), "Guindy": (13.0067, 80.2206),
        "Tambaram": (12.9249, 80.1000), "Nungambakkam": (13.0569, 80.2425),
    },
    "Pune": {
        "Koregaon Park": (18.5362, 73.8940), "Hinjewadi": (18.5913, 73.7389),
        "Kothrud": (18.5074, 73.8077), "Viman Nagar": (18.5679, 73.9143),
        "Baner": (18.5590, 73.7868), "Hadapsar": (18.5089, 73.9260),
        "Shivajinagar": (18.5308, 73.8475), "Wakad": (18.5975, 73.7698),
    },
}  # fmt: skip
SERVICE_KM = 40
_AREAS = {
    a.lower(): (c, a, *xy) for c, group in AREAS.items() for a, xy in group.items()
}
_CITIES = {c.lower(): c for c in cities} | {
    k.lower(): v for k, v in CITY_ALIASES.items()
}


def distance(a, b):
    """Kilometres between two points."""
    dy, dx = math.radians(b[0] - a[0]), math.radians(b[1] - a[1])
    h = (
        math.sin(dy / 2) ** 2
        + math.cos(math.radians(a[0]))
        * math.cos(math.radians(b[0]))
        * math.sin(dx / 2) ** 2
    )
    return 2 * 6371 * math.asin(math.sqrt(min(1, h)))


def mentioned(text, near=""):
    """(city, area, lat, lng) named in the text, or None. A city alone has no coordinates."""
    t = " ".join(re.findall(r"[a-z0-9]+", text.lower()))
    areas = [v for k, v in _AREAS.items() if re.search(rf"\b{re.escape(k)}\b", t)]
    if areas:
        return next((a for a in areas if a[0] == near), areas[0])
    for name in sorted(_CITIES, key=len, reverse=True):
        if re.search(rf"\b{name}\b", t):
            return _CITIES[name], "", None, None
    return None


def nearest(lat, lng):
    """The served city and closest known area for a device position, or None."""
    city = min(cities, key=lambda c: distance((lat, lng), cities[c]))
    if distance((lat, lng), cities[city]) > SERVICE_KM:
        return None
    area = min(AREAS[city], key=lambda a: distance((lat, lng), AREAS[city][a]))
    return city, area
