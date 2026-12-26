"""How a simulated order moves on, and how long it can still be changed. Pure functions.

A new order waits in PLACED until its change window closes. The deadline is fixed when the order
is placed and stored with it, so a later setting, a reload or an edit can never move it.
"""

import math
import os
import time

STEPS = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
STEP_SECONDS = max(1, int(os.getenv("STEP_SECONDS", "30")))
EDIT_SECONDS = max(0, int(os.getenv("EDIT_SECONDS", "300")))  # 0 turns the window off.
HOLD_MINUTES = math.ceil(EDIT_SECONDS / 60)  # Part of every estimate a customer sees.


def deadline(placed):
    """When changes close for an order placed at this moment, or None without a window."""
    return placed + EDIT_SECONDS if EDIT_SECONDS else None


def status(row, now=None):
    """row needs placed and cancelled. Orders from before the window have no edit_until."""
    if row["cancelled"]:
        return "CANCELLED"
    now = time.time() if now is None else now
    until = row["edit_until"] if "edit_until" in row.keys() else None  # noqa: SIM118  sqlite3.Row
    if until is None:
        done = int((now - row["placed"]) / STEP_SECONDS)
    elif now < until:
        done = 0
    else:
        done = 1 + int((now - until) / STEP_SECONDS)
    return STEPS[min(4, max(0, done))]


def editable(row, now=None):
    now = time.time() if now is None else now
    return bool(row["edit_until"]) and now < row["edit_until"] and status(row, now) == "PLACED"
