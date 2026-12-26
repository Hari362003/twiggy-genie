"""Current weather for a served city. Only the city's centre is sent, never an address.

WEATHER=0 turns it off. Every failure means "unknown", and ordering never depends on it.
"""

import os
import time

import httpx

from domain import cities

URL = os.getenv("WEATHER_URL", "https://api.open-meteo.com/v1/forecast")
KEEP = 15 * 60  # Ask at most this often per city.
FRESH = 90 * 60  # An older observation is not "now".
_seen = {}


async def fetch(city):
    """One observation: {"at": seconds, "rain": mm, "temp": °C}. Raises when there is none."""
    lat, lng = cities[city]
    async with httpx.AsyncClient(timeout=2.5) as http:
        r = await http.get(
            URL,
            params={
                "latitude": round(lat, 2),
                "longitude": round(lng, 2),
                "current": "temperature_2m,precipitation",
                "timeformat": "unixtime",
            },
        )
    now = r.raise_for_status().json()["current"]
    return {"at": now["time"], "rain": now["precipitation"], "temp": now["temperature_2m"]}


async def current(city):
    """{"rain": bool, "cold": bool, "hot": bool, "temp": °C}, or None when it can't be verified."""
    if os.getenv("WEATHER", "1") == "0":
        return None
    asked, seen = _seen.get(city, (0, None))
    if time.time() - asked > KEEP:
        try:
            seen = await fetch(city)
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            seen = None
        _seen[city] = (time.time(), seen)
    if not seen or time.time() - seen["at"] > FRESH:
        return None
    return {
        "rain": seen["rain"] > 0,
        "cold": seen["temp"] <= 18,
        "hot": seen["temp"] >= 32,
        "temp": round(seen["temp"]),
    }
