import asyncio
import json
import os
import time
from contextlib import asynccontextmanager
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import agent
import amendments
import cards
import commerce
import context
import demo
import groups
import places
import remarks
import report
import store
from account import GUEST, Account, Person, Place, locate
from domain import PolicyError, Profile, dishes, search
from gateway import mcp


@asynccontextmanager
async def lifespan(app):
    store.init()
    demo.seed()
    async with mcp.session_manager.run():
        yield


app = FastAPI(lifespan=lifespan)


@app.middleware("http")
async def authentication(request: Request, call_next):
    path = request.url.path
    if path == "/mcp/":  # Some clients add a slash. Treat both the same.
        path = request.scope["path"] = "/mcp"
    if path.startswith("/mcp") or (
        path.startswith("/api/")
        and not path.startswith("/api/join/")  # Friends hold a link, not an account.
        and path not in ["/api/login", "/api/signup", "/api/eval/token"]
    ):
        header = request.headers.get("authorization", "")
        token = header[7:] if header.lower().startswith("bearer ") else ""
        uid = store.identify(token)
        if not uid:
            return JSONResponse(
                {"error": "Authentication required"},
                401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        request.state.uid = uid
        request.state.token = token
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.exception_handler(PolicyError)
async def reject(request, exc):
    return JSONResponse({"detail": str(exc)}, 400)


class Credentials(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)
    password: str = Field(min_length=8, max_length=128)


class Signup(Credentials):
    profile: Profile


@app.post("/api/signup")
def signup(data: Signup):
    if data.profile.lat is None:  # "12 MG Road" is enough to place the address.
        spot = Place(city=data.profile.city, address=data.profile.address)
        data.profile = data.profile.model_copy(update=locate(spot))
    return store.issue(data.profile, data.email.lower(), data.password)


failures: dict[str, list[float]] = {}


@app.post("/api/login")
def login(data: Credentials):
    """Ten wrong passwords for one address lock it for five minutes."""
    email, now = data.email.lower(), time.time()
    recent = [t for t in failures.get(email, []) if now - t < 300]
    if len(recent) >= 10:
        raise HTTPException(429, "Too many attempts. Try again in five minutes.")
    try:
        token = store.issue(None, email, data.password)
    except PolicyError:
        if len(failures) > 10000:
            failures.clear()
        failures[email] = recent + [now]
        raise
    failures.pop(email, None)
    return token


@app.get("/eval-config")
def eval_config():
    """Lets the evaluator refuse to mix results from different models."""
    settings = agent.planner.config()
    host = urlsplit(settings[0]).hostname if settings else "rules"
    return {
        "agent": "v8.4",  # Change this when agent behaviour changes.
        "provider": os.getenv("LLM_PROVIDER") or host,
        "model": settings[1] if settings else "",
        "compact": os.getenv("LLM_COMPACT") == "1",
        "guided": os.getenv("LLM_GUIDED") == "1",
    }


@app.get("/eval-results")
def eval_results():
    """The saved evaluation runs, each measured separately. Needs no account."""
    return report.runs()


@app.get("/eval-cases")
def eval_cases():
    """The 200 development cases with sanitized replays. Needs no account."""
    return report.cases()


@app.get("/healthz")
def health():
    return {"ok": True}


@app.post("/api/logout")
def logout(request: Request):
    with store.transaction(True) as db:
        db.execute(
            "DELETE FROM sessions WHERE hash=?", (store.digest(request.state.token),)
        )
    return {"ok": True}


@app.post("/api/eval/token")
def fresh(profile: Profile):
    if os.getenv("EVAL_ENABLED", "1") != "1":
        raise HTTPException(404)
    return store.issue(profile)


def account(request: Request):
    return Account(request.state.uid)


Me = Annotated[Account, Depends(account)]


@app.get("/api/profile")
def profile(me: Me):
    return me.profile()


@app.put("/api/profile")
def update(me: Me, data: Profile):
    """Replace the profile. Dishes that no longer suit it leave the carts."""
    removed = me.save_profile(data)
    return {**data.model_dump(), "removed": removed}


@app.get("/api/orders")
def orders(me: Me):
    """now is the server's clock, which every countdown is measured against."""
    return {"orders": me.orders(), "now": time.time()}


@app.get("/api/usual")
def usual(me: Me):
    return {"items": me.usual()}


@app.get("/api/carts")
def carts(me: Me):
    return {"carts": me.carts(), "delivery_note": me.prefs().get("note", "")}


@app.post("/api/carts")
def new_cart(me: Me):
    return {"number": me.new_cart()}


@app.post("/api/carts/{number}/use")
def use_cart(me: Me, number: int):
    me.use(number)
    return {"carts": me.carts()}


@app.delete("/api/limits")
def clear_limits(me: Me):
    """The user removes the limits shown on the cart. Saved allergies are not limits."""
    me.keep_limits({})
    return {"carts": me.carts()}


class Pick(BaseModel):
    dish_id: str = Field(max_length=20)
    quantity: commerce.Qty = 1


@app.post("/api/pick")
def pick(me: Me, data: Pick):
    """A tap on a dish. It obeys the same limits as chat and opens another cart if needed."""
    dish = dishes.get(data.dish_id)
    if not dish:
        raise PolicyError("Unknown dish.")
    number = me.cart_for(dish["restaurant_id"])
    return commerce.add_to_cart(me.uid, data.dish_id, data.quantity, cart=number)


class ItemNote(BaseModel):
    """Only the length is checked in remarks.py, so that the refusal is readable."""

    line: str = Field(max_length=40)
    text: str = Field(max_length=4000)
    quantity: int | None = Field(None, ge=1, le=99)  # Some of the portions on that line.


class Note(BaseModel):
    text: str = Field(max_length=4000)


class Portions(BaseModel):
    line: str = Field(max_length=40)
    quantity: int = Field(ge=0, le=99)


@app.put("/api/carts/{number}/note")
def item_note(me: Me, number: int, data: ItemNote):
    result, line = remarks.note_item(me.uid, data.line, data.text, data.quantity, number)
    return {"carts": me.carts(), "line": line, "delivery_note": result.delivery_note}


@app.put("/api/carts/{number}/kitchen")
def kitchen_note(me: Me, number: int, data: Note):
    remarks.note_kitchen(me.uid, data.text, number)
    return {"carts": me.carts()}


@app.put("/api/carts/{number}/line")
def line_quantity(me: Me, number: int, data: Portions):
    remarks.set_line(me.uid, data.line, data.quantity, number)
    return {"carts": me.carts()}


@app.put("/api/delivery-note")
def delivery_note(me: Me, data: Note):
    return {"delivery_note": remarks.note_delivery(me.uid, data.text)}


@app.delete("/api/review")
def back_to_cart(me: Me):
    """Leave the checkout. A delayed yes for it no longer counts."""
    me.withdraw()
    return {"ok": True}


class Amend(amendments.Draft):
    revision: int = Field(ge=1)


class Approval(BaseModel):
    confirmation_id: str = Field(max_length=80)


@app.post("/api/orders/{order_id}/changes")
def review_changes(me: Me, order_id: str, data: Amend):
    """What a change to a placed order would do. Nothing is saved yet."""
    draft = amendments.Draft(**data.model_dump(exclude={"revision"}))
    return amendments.review(me.uid, order_id, data.revision, draft)


@app.post("/api/orders/{order_id}/changes/confirm")
def confirm_changes(me: Me, order_id: str, data: Approval):
    return amendments.confirm(me.uid, order_id, data.confirmation_id)


@app.delete("/api/orders/{order_id}/changes")
def discard_changes(me: Me, order_id: str):
    amendments.discard(me.uid, order_id)
    return {"ok": True}


class Share(BaseModel):
    restaurant_id: str = Field(max_length=20)
    host: groups.Name


@app.post("/api/group")
def share(me: Me, data: Share):
    """Open a cart to friends. Asking again returns the same link."""
    return groups.start(me.uid, data.restaurant_id, data.host)


class Shared(BaseModel):
    dish_id: str = Field(max_length=20)
    on: bool


@app.put("/api/group/{number}/shared")
def share_dish(me: Me, number: int, data: Shared):
    """Split one of the host's dishes between everyone, or stop splitting it."""
    groups.share(me.uid, number, data.dish_id, data.on)
    return {"carts": me.carts()}


class Gate(BaseModel):
    open: bool


@app.put("/api/group/{number}")
def gate(me: Me, number: int, data: Gate):
    groups.gate(me.uid, number, data.open)
    return {"carts": me.carts()}


@app.delete("/api/group/{number}")
def end_group(me: Me, number: int):
    groups.end(me.uid, number)
    return {"carts": me.carts()}


@app.delete("/api/group/{number}/friends/{friend}")
def remove_friend(me: Me, number: int, friend: int):
    groups.remove(me.uid, number, friend)
    return {"carts": me.carts()}


def friend_token(request: Request):
    header = request.headers.get("authorization", "")
    return header[7:] if header.lower().startswith("bearer ") else ""


Token = Annotated[str, Depends(friend_token)]


@app.exception_handler(groups.Stranger)
async def stranger(request, exc):
    return JSONResponse({"detail": str(exc)}, 401)


@app.get("/api/join/{code}")
def invited(code: str):
    return groups.invitation(code)


@app.post("/api/join/{code}")
def join(code: str, data: groups.Guest):
    return groups.join(code, data)


@app.get("/api/join/{code}/order")
def friend_order(code: str, token: Token):
    return groups.view(code, token)


@app.put("/api/join/{code}/order")
def friend_choose(code: str, token: Token, data: groups.Choice):
    return groups.choose(code, token, data)


@app.put("/api/join/{code}/me")
def friend_rules(code: str, token: Token, data: groups.Eats):
    return groups.update(code, token, data)


@app.get("/api/memory")
def memory(me: Me):
    return {
        "people": [{"name": k, **v} for k, v in me.people().items() if k != GUEST],
        "taste": me.taste(),
        "wishes": me.prefs(),
    }


class Wishes(BaseModel):
    """What the memory panel can change. Leaving one out keeps it."""

    quiet: bool | None = None
    plain: bool | None = None
    spice: Literal["", "mild", "spicy"] | None = None


@app.put("/api/wishes")
def wishes(me: Me, data: Wishes):
    return me.wish(**{k: v or None for k, v in data.model_dump(exclude_unset=True).items()})


@app.put("/api/people")
def save_person(me: Me, data: Person):
    _, removed = me.save_person(data.name, data.diet, data.allergens, replace=True)
    return {"removed": removed}


@app.delete("/api/people/{name}")
def forget_person(me: Me, name: str):
    return {"removed": me.forget_person(name)}


@app.get("/api/places")
def saved_places(me: Me):
    return {"areas": {c: list(a) for c, a in places.AREAS.items()}, "saved": me.places()}  # fmt: skip


@app.post("/api/location")
def move(me: Me, data: Place):
    p, paused = me.move(data)
    return {"profile": p, "message": context.moved(p, paused)}


@app.delete("/api/places/{label}")
def forget_place(me: Me, label: str):
    me.forget_place(label)
    return {"ok": True}


@app.get("/api/home")
def home(me: Me):
    """Cards for the first screen: what is open and suits the user, nearest first."""
    p, taste = me.eater(), me.taste(me.serving())
    found = search(p, limit=500, sort="eta").items
    return {"cards": cards.restaurants(found, taste, limit=10, dish=False), "taste": taste}  # fmt: skip


@app.post("/api/commerce/{tool}")
def api(tool: str, request: Request, params: dict):
    if {"uid", "name"} & params.keys():
        raise HTTPException(422, "Reserved parameters")
    return commerce.execute(request.state.uid, tool, **params)


@app.get("/api/events")
async def events(request: Request):
    async def stream():
        last = None
        while True:
            result = commerce.execute(request.state.uid, "track_order")
            live = [
                o
                for o in commerce.orders(request.state.uid)
                if o.status not in ("DELIVERED", "CANCELLED")
            ]
            current = json.dumps(
                {
                    "order": result.order and result.order.model_dump(),
                    "live": [o.model_dump() for o in live],
                }
            )
            if last != current:
                yield f"data: {json.dumps({**json.loads(current), 'now': time.time()})}\n\n"
                last = current
            if result.order and not live:
                return
            await asyncio.sleep(2)
            if not store.identify(request.state.token):
                return

    return StreamingResponse(stream(), media_type="text/event-stream")


@app.post("/api/chat")
async def chat(data: agent.Turn, request: Request):
    return StreamingResponse(
        agent.chat(request.state.token, data),
        media_type="application/x-ndjson",
    )


app.router.routes.extend(mcp.streamable_http_app().routes)


@app.get("/login", include_in_schema=False)
def login_page():
    return FileResponse("web/login.html")


@app.get("/join/{code}", include_in_schema=False)
def join_page(code: str):
    return FileResponse("web/join.html")


@app.get("/evaluation", include_in_schema=False)
def evaluation_page():
    return FileResponse("web/evaluation.html")


app.mount("/", StaticFiles(directory="web", html=True))
