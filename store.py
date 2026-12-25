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
  CREATE TABLE IF NOT EXISTS places(uid INTEGER REFERENCES users,label TEXT COLLATE NOCASE,city TEXT NOT NULL,address TEXT NOT NULL,lat REAL,lng REAL,PRIMARY KEY(uid,label));
  """)
        # A database from V7 or earlier kept a single cart on the user row.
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
class Cart:
    """One basket: one restaurant, the people who will eat it, and the limits stated for it."""

    number: int
    lines: dict[str, int] = field(default_factory=dict)
    people: list[str] = field(default_factory=list)  # Empty means the account holder.
    limits: dict = field(default_factory=dict)


def profile(db, uid):
    row = db.execute("SELECT profile FROM users WHERE id=?", (uid,)).fetchone()
    return Profile.model_validate_json(row["profile"])


def people(db, uid):
    rows = db.execute("SELECT * FROM people WHERE uid=? ORDER BY name", (uid,))
    return {
        r["name"]: {"diet": r["diet"], "allergens": json.loads(r["allergens"])}
        for r in rows
    }


def carts(db, uid):
    rows = db.execute("SELECT * FROM carts WHERE uid=? ORDER BY number", (uid,))
    return {
        r["number"]: Cart(
            r["number"], *(json.loads(r[k]) for k in ("lines", "people", "limits"))
        )
        for r in rows
    }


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
