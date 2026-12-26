"""Test logins for reviewers. They are public on purpose and hold only made-up details."""

import os

import store
from domain import PolicyError, Profile

PASSWORD = "twiggy-demo-2026"
LOGINS = {
    "veg@example.com": {"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500},
    "jain@example.com": {"city": "Mumbai", "diet": "jain", "budget": 600},
    "nonveg@example.com": {"city": "Hyderabad", "diet": "nonveg", "allergens": ["dairy"], "budget": 1000},
}


def seed():
    """Create the missing ones. An existing account keeps its profile, carts and orders."""
    if os.getenv("DEMO_LOGINS", "1") != "1" or os.getenv("EVAL_ENABLED", "1") != "1":
        return
    with store.transaction() as db:
        known = {r["email"] for r in db.execute("SELECT email FROM users WHERE email IS NOT NULL")}
    for email in LOGINS.keys() - known:
        try:
            store.issue(Profile(**LOGINS[email]), email, PASSWORD)
        except PolicyError:
            pass  # Another process created it first.
