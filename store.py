"""Persistence and identity. One connection per unit of work."""

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass, field

from domain import PolicyError, Profile, together

DB = os.getenv("TWIGGY_DB", "twiggy.db")
MAX_CARTS = 5


@contextmanager
def transaction(write=False):
    db = sqlite3.connect(DB, timeout=8)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    finally:
        db.close()


def init():
    with transaction(True) as db:
        db.executescript("""
  CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,email TEXT UNIQUE,password TEXT,profile TEXT NOT NULL,active INTEGER DEFAULT 1,ticket TEXT,ticket_cart INTEGER,expires REAL,extra INTEGER DEFAULT 0);
  CREATE TABLE IF NOT EXISTS sessions(hash TEXT PRIMARY KEY,uid INTEGER REFERENCES users,expires REAL);
  CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,uid INTEGER REFERENCES users,placed REAL,payload TEXT,cancelled INTEGER DEFAULT 0);
  CREATE INDEX IF NOT EXISTS history ON orders(uid,placed);
  CREATE TABLE IF NOT EXISTS carts(uid INTEGER REFERENCES users,number INTEGER,lines TEXT NOT NULL,people TEXT NOT NULL,limits TEXT NOT NULL,PRIMARY KEY(uid,number));
  CREATE TABLE IF NOT EXISTS people(uid INTEGER REFERENCES users,name TEXT COLLATE NOCASE,diet TEXT NOT NULL,allergens TEXT NOT NULL,PRIMARY KEY(uid,name));
  CREATE TABLE IF NOT EXISTS groups(code TEXT PRIMARY KEY,uid INTEGER REFERENCES users,number INTEGER,restaurant_id TEXT NOT NULL,host TEXT NOT NULL,expires REAL,state TEXT NOT NULL,order_id TEXT);
  CREATE UNIQUE INDEX IF NOT EXISTS sharing ON groups(uid,number) WHERE state IN ('open','closed');
  CREATE TABLE IF NOT EXISTS friends(id INTEGER PRIMARY KEY AUTOINCREMENT,code TEXT REFERENCES groups,hash TEXT UNIQUE,name TEXT COLLATE NOCASE,diet TEXT NOT NULL,allergens TEXT NOT NULL,lines TEXT NOT NULL,UNIQUE(code,name));
  CREATE TABLE IF NOT EXISTS memory(uid INTEGER PRIMARY KEY REFERENCES users,prefs TEXT NOT NULL DEFAULT '{}',state TEXT NOT NULL DEFAULT '{}');
  CREATE TABLE IF NOT EXISTS tickets(hash TEXT PRIMARY KEY,uid INTEGER REFERENCES users,basis TEXT NOT NULL,total INTEGER NOT NULL,expires REAL NOT NULL,state TEXT NOT NULL,order_id TEXT);
  CREATE TABLE IF NOT EXISTS cart_notes(uid INTEGER REFERENCES users,number INTEGER,items TEXT NOT NULL,kitchen TEXT NOT NULL,PRIMARY KEY(uid,number));
  CREATE TABLE IF NOT EXISTS amendments(hash TEXT PRIMARY KEY,uid INTEGER REFERENCES users,order_id TEXT REFERENCES orders,revision INTEGER NOT NULL,draft TEXT NOT NULL,basis TEXT NOT NULL,total INTEGER NOT NULL,expires REAL NOT NULL,state TEXT NOT NULL);
  CREATE TABLE IF NOT EXISTS order_history(order_id TEXT REFERENCES orders,revision INTEGER,at REAL NOT NULL,payload TEXT NOT NULL,difference INTEGER NOT NULL,PRIMARY KEY(order_id,revision));
  CREATE TABLE IF NOT EXISTS places(uid INTEGER REFERENCES users,label TEXT COLLATE NOCASE,city TEXT NOT NULL,address TEXT NOT NULL,lat REAL,lng REAL,PRIMARY KEY(uid,label));
  """)
        columns = {r["name"] for r in db.execute("PRAGMA table_info(groups)")}
        if "shared" not in columns:
            db.execute("ALTER TABLE groups ADD COLUMN shared TEXT NOT NULL DEFAULT '[]'")
        # Orders placed before changes were possible keep a NULL deadline, so they stay closed.
        columns = {r["name"] for r in db.execute("PRAGMA table_info(orders)")}
        for name, kind in {
            "edit_until": "REAL",
            "revision": "INTEGER NOT NULL DEFAULT 1",
            "terms": "TEXT NOT NULL DEFAULT '{}'",
        }.items():
            if name not in columns:
                db.execute(f"ALTER TABLE orders ADD COLUMN {name} {kind}")
        # An older database kept a single cart on the user row.
        columns = {r["name"] for r in db.execute("PRAGMA table_info(users)")}
        if "active" not in columns:
            db.execute("ALTER TABLE users ADD COLUMN active INTEGER DEFAULT 1")
            db.execute("ALTER TABLE users ADD COLUMN ticket_cart INTEGER")
            db.execute("UPDATE users SET ticket=NULL,expires=NULL,extra=0")
            db.execute(
                "INSERT INTO carts SELECT id,1,cart,'[]','{}' FROM users WHERE cart<>'{}'"
            )


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def password(value, salt):
    return hashlib.scrypt(
        value.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=2, maxmem=67108864
    ).hex()


def issue(profile=None, email=None, secret=None):
    salt = secrets.token_hex(16)
    if profile:
        encoded = salt + ":" + password(secret, salt) if secret else None
        try:
            with transaction(True) as db:
                uid = db.execute(
                    "INSERT INTO users(email,password,profile) VALUES(?,?,?)",
                    (email, encoded, profile.model_dump_json()),
                ).lastrowid
        except sqlite3.IntegrityError:
            raise PolicyError("Email already registered.")
    else:
        with transaction() as db:
            row = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        actual = password(secret, row["password"].split(":")[0] if row else salt)
        if not row or not hmac.compare_digest(actual, row["password"].split(":")[1]):
            raise PolicyError("Invalid credentials.")
        uid = row["id"]
    token = secrets.token_urlsafe(32)
    with transaction(True) as db:
        db.execute(
            "INSERT INTO sessions VALUES(?,?,?)",
            (digest(token), uid, time.time() + 86400),
        )
    return {"token": token}


def identify(token):
    with transaction() as db:
        row = db.execute(
            "SELECT uid FROM sessions WHERE hash=? AND expires>?",
            (digest(token), time.time()),
        ).fetchone()
        return row[0] if row else None


@dataclass
class Friend:
    """Someone who joined by link. Their dishes are checked against their own diet and allergies."""

    id: int
    name: str
    diet: str
    allergens: list[str]
    lines: dict[str, int]

    def eats(self, p):
        """The host's delivery point with this friend's food rules."""
        return p.model_copy(update={"diet": self.diet, "allergens": self.allergens})


@dataclass
class Group:
    """A cart shared by link. It stays with one restaurant."""

    code: str
    restaurant_id: str
    host: str
    expires: float
    state: str  # open or closed while the cart is waiting, then placed or ended.
    friends: list[Friend] = field(default_factory=list)
    shared: list[str] = field(default_factory=list)  # The host's dishes that everyone splits.

    @property
    def open(self):
        return self.state == "open" and time.time() < self.expires


@dataclass
class Cart:
    """One basket: one restaurant, the people who will eat it, and the limits stated for it."""

    number: int
    lines: dict[str, int] = field(default_factory=dict)
    people: list[str] = field(default_factory=list)  # Empty means the account holder.
    limits: dict = field(default_factory=dict)
    group: Group | None = None
    # dish id: [{"id", "text", "quantity"}]. Portions that are not listed have no note.
    notes: dict[str, list[dict]] = field(default_factory=dict)
    kitchen: str = ""  # A note for the whole order, such as how to pack it.

    def servings(self):
        """Every (dish, quantity, friend). The account holder's own dishes have no friend."""
        for key, n in self.lines.items():
            yield key, n, None
        for friend in self.group.friends if self.group else ():
            for key, n in friend.lines.items():
                yield key, n, friend

    def portions(self):
        """Every (dish, quantity, friend, line id, note). A noted portion is its own line."""
        for key, n, friend in self.servings():
            marks = [] if friend else self.marks(key)
            for m in marks:
                yield key, m["quantity"], None, f"{key}:{m['id']}", m["text"]
            if plain := n - sum(m["quantity"] for m in marks):
                yield key, plain, friend, key, ""

    def marks(self, key):
        """The notes on one dish, cut to the portions that are still in the cart."""
        left, kept = self.lines.get(key, 0), []
        for m in self.notes.get(key, []):
            if n := min(left, m["quantity"]):
                kept.append({**m, "quantity": n})
                left -= n
        return kept

    @property
    def count(self):
        return sum(n for _, n, _ in self.servings())

    @property
    def busy(self):
        """In use, so its number cannot be given to another order."""
        return bool(self.lines or self.group)


def recall(db, uid):
    """(preferences the user stated, short-lived conversation state) for one user."""
    row = db.execute("SELECT prefs,state FROM memory WHERE uid=?", (uid,)).fetchone()
    return (json.loads(row["prefs"]), json.loads(row["state"])) if row else ({}, {})


def retain(db, uid, **parts):
    """Store prefs or state. The other one is left as it was."""
    db.execute("INSERT OR IGNORE INTO memory(uid) VALUES(?)", (uid,))
    for column in ("prefs", "state"):
        if column in parts:
            db.execute(
                f"UPDATE memory SET {column}=? WHERE uid=?",
                (json.dumps(parts[column]), uid),
            )


def profile(db, uid):
    row = db.execute("SELECT profile FROM users WHERE id=?", (uid,)).fetchone()
    return Profile.model_validate_json(row["profile"])


def people(db, uid):
    rows = db.execute("SELECT * FROM people WHERE uid=? ORDER BY name", (uid,))
    return {
        r["name"]: {"diet": r["diet"], "allergens": json.loads(r["allergens"])}
        for r in rows
    }


def friends(db, code):
    rows = db.execute("SELECT * FROM friends WHERE code=? ORDER BY id", (code,))
    return [
        Friend(
            r["id"], r["name"], r["diet"], *(json.loads(r[k]) for k in ("allergens", "lines"))
        )
        for r in rows
    ]  # fmt: skip


def group(db, row):
    return Group(
        *(row[k] for k in ("code", "restaurant_id", "host", "expires", "state")),
        friends(db, row["code"]),
        json.loads(row["shared"]),
    )


def carts(db, uid):
    rows = db.execute("SELECT * FROM carts WHERE uid=? ORDER BY number", (uid,))
    found = {
        r["number"]: Cart(
            r["number"], *(json.loads(r[k]) for k in ("lines", "people", "limits"))
        )
        for r in rows
    }
    for r in db.execute("SELECT * FROM cart_notes WHERE uid=?", (uid,)):
        if cart := found.get(r["number"]):
            cart.notes, cart.kitchen = json.loads(r["items"]), r["kitchen"]
    shared = db.execute(
        "SELECT * FROM groups WHERE uid=? AND state IN ('open','closed')", (uid,)
    )
    for r in shared.fetchall():
        found.setdefault(r["number"], Cart(r["number"])).group = group(db, r)
    return dict(sorted(found.items()))


def eater(db, uid, cart):
    """The profile that every dish in this cart must satisfy."""
    me = profile(db, uid)
    return together(me, people(db, uid), cart.people)


def user(db, uid, number=0):
    """The user row, the profile that governs the cart, and the cart itself."""
    u = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    number = number or u["active"]
    cart = carts(db, uid).get(number) or Cart(number)
    return u, eater(db, uid, cart), cart
