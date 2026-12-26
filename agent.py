"""Genie uses a real Streamable HTTP MCP client, including for local inference."""

import asyncio
import json
import os
import re
import time

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel, Field

import amend_chat
import answers
import context
import groups
import language
import mealplan
import nlu
import places
import planner
import remarks_chat
import rules
import store
from account import Account, Place
from domain import Payment, PolicyError, Result, allowed, dishes
from rules import Rejected

MCP_URL = os.getenv("MCP_URL") or f"http://127.0.0.1:{os.getenv('PORT', '8000')}/mcp"


TOOL_SECONDS = float(os.getenv("TOOL_TIMEOUT", "20"))


class Down(Rejected):
    """A tool did not answer, so its result is unknown. That is not the same as "nothing found"."""


class Exchange(BaseModel):
    question: str = Field(max_length=800)
    answer: str = Field(max_length=1200)


class Turn(BaseModel):
    context: list[Exchange] = Field(default_factory=list, max_length=3)
    text: str = Field(min_length=1, max_length=800)
    confirmation_id: str = ""
    previous: str = Field(default="", max_length=800)
    look: bool = False  # The user asked for ideas only. It can restrict, never permit.
    spoken: str = Field(default="", max_length=800)  # The user's own words, set by the server.
    patient: bool = False  # Evaluation: wait for quota and never use the backup.
    pending: rules.Pending | None = None
    payment: Payment = "cod"
    offers: list[rules.Offer] = Field(default_factory=list, max_length=40)  # A city's restaurants fit.


async def handle(turn, call, usage, session, account, state):
    """Decide who answers. Order matters: meaning first, then commands, then the model.

    1. Facts about people are saved before anything else can touch a cart.
    2. Negated instructions are dropped. Questions are answered without writing.
    3. Who, where and which cart are settled (see context.py).
    4. Fixed commands and clear edits are deterministic, so a model never handles approval.
    """
    setting = context.Setting(turn, call, account)
    memory = setting.state = account.state()
    ask = memory.pop("ask", None)
    lang = listen(turn, account, memory)
    had_ticket, talk = turn.confirmation_id, None
    try:
        reply = await opening(turn, call, account, memory, setting, ask)
        if reply and setting.talk:
            await remarks_chat.attach(setting.talk, reply, setting.notes)
        reply = reply or await setting.settle()
        if not reply:
            p = account.eater()
            talk = state["talk"] = rules.Conversation(
                turn, p, call, account, setting.fixed
            )
            talk.state = memory
            if not nlu.question(turn.text):
                talk.keep_exclusions()
                if held := talk.hold_firm():
                    setting.notes.append(held)
            reply = setting.command and await setting.command(talk)
            reply = reply or await respond(talk, nlu.intent(turn.text), usage, session)
            if talk.left_out and (reply.cards or reply.result or "No match" in reply.text):  # fmt: skip
                remind(reply, talk)
            await remarks_chat.attach(talk, reply, setting.notes)
            if had_ticket and talk.wrote and reply.kind in ("cart", "note"):
                # "Yes, but make it three" changed what was approved, so show it and ask again.
                fresh = await talk.show()
                if fresh.result:
                    fresh.text = "I've updated the cart, so please review it again.\n" + fresh.text
                    fresh.lead = "I've updated the cart, so please review it again. " + fresh.lead
                    reply = fresh
    except (Rejected, PolicyError) as e:
        reply = rules.Reply(text=str(e))
    if talk and talk.limits.strict:
        # Repeat the limit the way the user said it: "under ₹300", not "₹299".
        cap = talk.limits.max_price
        reply.text = re.sub(rf"\b(budget of|limit of|over the) ₹{cap}\b", rf"\1 under ₹{cap + 1}", reply.text)
    if reply.cards and not reply.layout and (last := memory.get("last")):
        reply.filters = answers.filters(nlu.Plan(**last["plan"]), (talk or setting.talk).p if talk or setting.talk else account.eater())
    account.keep_state(memory)
    prefs = account.prefs()
    if spoken := language.say(reply.kind, lang, reply.facts):
        reply.text = reply.lead = spoken
    if prefs.get("plain"):
        reply.cards, reply.lead = [], ""
    if setting.notes:
        note = " ".join(setting.notes)
        reply.text = note + "\n" + reply.text
        reply.lead = reply.lead and note + "\n" + reply.lead
    return reply


def listen(turn, account, memory):
    """Settle the language and put the request into words the parser knows."""
    for pair in turn.context:  # A PIN typed earlier must not reach a model.
        pair.question = answers.scrub(pair.question)
    turn.previous = language.english(answers.scrub(turn.previous)) if turn.previous else ""
    wanted = language.switch(turn.text)
    heard = language.detect(turn.text)
    if wanted:
        account.wish(lang=wanted)
        memory["switched"] = True
    elif heard and heard != "en":
        memory["lang"] = heard
    elif heard == "en":
        memory.pop("lang", None)
    lang = wanted or memory.get("lang") or account.prefs().get("lang") or "en"
    turn.spoken = turn.text
    if not answers.SECRET.search(turn.text):
        turn.text = nlu.plainly(language.english(turn.text))[:800]
    return lang


async def opening(turn, call, account, memory, setting, ask):
    """Everything that can be settled before reading the message as a food request."""
    talk = rules.Conversation(turn, account.eater(), call, account)
    talk.state = memory
    if memory.pop("switched", None):
        if last := memory.get("last"):
            plan = nlu.Plan(**last["plan"])
            return await (talk.listing(plan) if last["kind"] == "list" else talk.recommend(plan))
        lang = language.NAMES[account.prefs()["lang"]]
        return rules.Reply(text=f"Okay, I'll reply in {lang} where I can. What would you like?", kind="hungry")
    fill(turn, account, setting)
    if turn.pending and turn.pending.slot == "diners" and mealplan.GROUP.search(nlu.clean(turn.text)):  # fmt: skip
        return await answers.plan_meal(talk, nlu.clean(f"{turn.pending.text}: {turn.text}"))
    if turn.pending and not turn.pending.slot:
        return None  # Someone's diet is being answered.
    said = nlu.intent(turn.text)
    if what := memory.get("doubt"):  # "Is wheat an allergy for you?" is still unanswered.
        if nlu.allergies(turn.text)[0]:
            del memory["doubt"]
        elif said == "yes" and not turn.offers:
            del memory["doubt"]
            turn.text = f"I'm allergic to {what}"
            return None
        elif said == "no" or re.match(r"no\b", nlu.clean(turn.text)):
            del memory["doubt"]
            return rules.Reply(text=f"Okay, I won't treat {what} as an allergy. Your cart is unchanged.")
        elif said == "preview" or nlu.paying(turn.text) or re.search(r"\bcheck ?out\b|\bplace\b", nlu.clean(turn.text)):
            return answers.doubt(talk, what)
    if ask and ask["do"] in ASKED and not turn.confirmation_id:
        words = nlu.clean(turn.text).rstrip(".! ")
        accepts = CALL_OFF if ask["do"] == "cancel" else ACCEPT
        if said == "yes" or accepts.match(words):
            return await agreed(ask, talk)
        if said == "no" or re.match(r"(?:no\b.*|keep (?:it|my order)|not now)$", nlu.clean(turn.text).rstrip(".!")):  # fmt: skip
            kept = "Okay, your order is still active." if ask["do"] == "cancel" else "Okay, I've left everything as it was."
            return rules.Reply(text=kept)
    talk = setting.talk = rules.Conversation(turn, account.eater(), call, account)
    talk.state = memory
    if len(turn.offers) == 1 and ACCEPT.match(nlu.clean(turn.text).rstrip(".! ")):
        return await talk.take(turn.offers[0])
    if len(turn.offers) > 1 and ACCEPT.match(nlu.clean(turn.text).rstrip(".! ")) and not turn.offers[-1].replace_id:
        return rules.Reply(text="Which one? Say first, second or the dish name.", offers=turn.offers)
    if ask and (reply := await picked(ask, talk)):
        return reply
    return (
        answers.guard(talk)
        or await amend_chat.handle(talk, setting.notes)
        or await remarks_chat.handle(talk, setting.notes)
        or await answers.early(talk)
        or await answers.inquire(talk)
    )


async def picked(ask, talk):
    """An answer to "which dish?" or "which order?". Anything else drops the question."""
    if ask["do"] == "note":
        return await remarks_chat.answered(ask, talk)
    if ask["do"] == "which order":
        return await amend_chat.chosen(ask, talk)
    if ask["do"] == "order change":
        return await amend_chat.answered(ask, talk)
    if ask["do"] == "order note":
        return await amend_chat.noted(ask, talk)


ASKED = ("cancel", "another", "repeat", "plan")  # Questions that a yes or no answers.
# Agreeing to one suggestion on screen. It can fill a cart. It can never place an order.
ACCEPT = re.compile(
    r"^(?:(?:yes|ok|okay|sure|fine|yeah)[ ,]+)*that one(?: please)?$|^(?:(?:haan?|ok|yes)[ ,]+)*(?:daa?l do|add kar ?do|le lo|chalega)$|^(?:(?:yes|yeah|yep|ok|okay|sure|haan|please|fine|alright|cool|great)[ ,]+)*(?:add|take|get|i'll take|i want|let's have|go with) (?:it|that|this|the)(?: one| dish| special)?(?: please| to (?:my|the) cart| as well| too| also| from [a-z' ]+ ?\d*)*[.! ]*$"
)


CALL_OFF = re.compile(r"^(?:(?:yes|yeah|yep|ok|okay|sure|haan|please|fine|alright|cool|great)[ ,]+)*cancel (?:it|that|the order|my order)(?: please)?$")


def fill(turn, account, setting):
    """Save what a guest has just said about themselves in place of a default."""
    unsure = account.profile().unsure
    slot = turn.pending and turn.pending.slot
    if slot in ("diet", "city") or unsure:
        text = nlu.clean(turn.text)
        plan = nlu.extract(text)
        diet = nlu.diet_said(text) if slot in ("diet", "city") else plan.diet or ("nonveg" if plan.nonveg else None)  # fmt: skip
        theirs = nlu.eaters(turn.text, account.people())[0] or nlu.question(turn.text)
        if diet and "diet" in unsure and not theirs and not nlu.NEGATED.search(text):
            account.settle_guess(diet=diet)
            setting.notes.append(f"Noted: {context.DIETS[diet]}.")
        spot = places.mentioned(turn.text) if slot in ("diet", "city") else None
        if spot:
            account.move(Place(city=spot[0], area=spot[1]))
        if slot in ("diet", "city") and (diet or spot):
            turn.text, turn.pending = turn.pending.text, None


async def agreed(ask, talk):
    """A yes to a question Genie just asked. Every write is checked again by the server."""
    account = talk.account
    if ask["do"] == "cancel":
        return await talk.cancelled(ask["id"])
    if ask["do"] == "another":
        plan = talk.limits.model_copy(update={"query": ask["text"], "cuisine": ask.get("cuisine", ""), "clarify": False})
        return await talk.recommend(plan)
    if ask["do"] == "repeat":
        order = next(o for o in account.orders() if o.order_id == ask["id"])
        if account.holding() or account.sharing():
            account.new_cart(account.serving())
        for i in order.items:
            r = await talk.call("add_to_cart", dish_id=i.id, quantity=i.quantity)
        return await talk.done(r, f"Added your last completed order from {order.items[0].restaurant}.")
    p, mine, seats = account.profile(), {}, []
    for s in ask["seats"]:
        fits = allowed(dishes[s["dish_id"]], p.diet, p.allergens)
        if not mine and fits and (s["name"] == "me" or s["diet"] == p.diet):
            mine[s["dish_id"]] = 1
        else:
            seats.append(groups.Seat(**{**s, "name": "Host" if s["name"] == "me" else s["name"]}))
    groups.seat_all(account.uid, ask["place"], mine, seats, ask["limits"])
    r = await talk.call("view_cart")
    text = f"Added the plan to Cart {r.cart}.\n{rules.summary(r)}"
    return rules.Reply(text=text, result=r, suggest=[rules.checkout(r)])


def remind(reply, talk):
    """Mention a remembered allergy when it changed what this request could find."""
    count = sum(talk.left_out.values())
    what = " and ".join(k.replace("_", " ") for k in sorted(talk.left_out))
    whose = rules.names(talk.people)
    dishes = "1 dish that lists" if count == 1 else f"{count} dishes that list"
    reply.notice = (
        f"I remember the {what} allergy for {whose}, so I left out {dishes} it."
    )
    if not talk.people:
        reply.suggest = [*reply.suggest, "This is for someone else"]


async def respond(talk, name, usage, session):
    turn, call = talk.turn, talk.call
    asking = nlu.question(turn.text)
    if asking:
        answer = await talk.ask()
        if answer:
            return answer
        name = None if name not in ("track", "cart") else name
    reading = asking or turn.look
    settings = planner.config()
    if name in ("yes", "soft") and settings and turn.context:
        # Without a ticket or an offer, "yes" answers the model's last question.
        if not turn.confirmation_id and not turn.offers:
            if not (await call("view_cart")).items:
                name = None
    if not name and not reading and talk.now.clarify and nlu.paying(turn.text):
        name, turn.payment = "pay", nlu.paying(turn.text)
    if name == "greet":
        return answers.greet(talk)
    if name == "track":
        return await answers.standing(talk)
    if name == "usual" and (gone := answers.usual_gone(talk)):
        return gone
    if name:
        return await talk.command(name)
    if not turn.confirmation_id and (reply := await answers.onward(talk)):
        return reply  # Before a model, which would search again and find the same dishes.
    if nlu.directory(turn.text):
        return await talk.browse(nlu.clean(turn.text))  # The same list in every mode.
    if not turn.confirmation_id or turn.look:
        # "You choose", "another one" and "sort by price" have one right answer.
        reply = await answers.refine(talk) or await answers.choose(talk)
        reply = reply or await answers.hungry(talk) or answers.feeling(talk)
        if reply:
            return reply
    if asking and not settings:
        return (
            await talk.browse(nlu.clean(turn.text))
            if talk.now.query
            else rules.Reply(
                text="I can help with food orders. Which dish or cuisine would you like?"
            )
        )
    reply = None if reading else await talk.gate()
    if reply:
        return reply
    if not settings:
        return await talk.reply()
    text = nlu.clean(turn.text).rstrip(".!")
    # Clear edits such as "make it two" need no model. Anything else goes to it.
    cart = await call("view_cart") if talk.account.holding() else Result()
    home = cart.items[0].restaurant_id if cart.items else ""
    if not reading:
        if talk.statement(text, cart):
            return await talk.noted(cart)
        if re.fullmatch(nlu.NO_LIMIT, text):
            return await talk.unlimit()
        edited = await talk.edit(text, cart) if cart.items else None
        if edited and edited.text != rules.WHICH:
            return edited
        if home and re.search(r"\b(?:remove|delete|drop)", text):
            return rules.Reply(text=rules.WHICH + " Your cart is unchanged.")
        if not cart.items and not turn.context and rules.EDITS.match(text):
            return rules.Reply(text=rules.NOTHING)
        # Nothing to search for, so ask. After a question of ours the model reads the answer.
        asked = turn.context and turn.context[-1].answer.rstrip().endswith("?")
        if nlu.vague(text) and not asked:
            return rules.Reply(text=rules.UNCLEAR, suggest=rules.STARTERS)
    if not reading and (unclear := await talk.either()):
        return unclear
    if nlu.browsing(text) and talk.now.restaurant_name and not talk.now.query:
        return await talk.browse(text)  # A menu needs no judgement.
    tools = (await session.list_tools()).tools
    try:
        text, result = await planner.run(
            turn, talk.p, call, tools, usage, settings, talk.now, talk.prior, home
        )
    except planner.AgentError as e:
        # The backup is always labelled, and never runs after the cart has changed.
        if (
            turn.patient
            or usage.get("changed")
            or os.getenv("LLM_FALLBACK", "1") != "1"
        ):
            raise
        usage["fallback"] = str(e)
        return await talk.unaided(reading)
    if usage.get("unavailable"):
        return await talk.unaided(reading, tried=True)
    if usage.get("changed"):
        return await talk.added(result, cart)
    if result and result.confirmation_id:
        # The model may ask for a preview, but the stated limits still decide.
        return await talk.show()
    if usage.get("found") and not text:
        head = "I couldn't find exactly that." if usage.get("strayed") else ""
        return talk.present(result.items, head or "Here is what I found.", first=home)
    return rules.Reply(text=text, result=result)


def summarize(name, args, r):
    """One readable trace line. Tickets never appear in it."""
    hide = {"confirmation_id", "limit", "offset"}
    dull = (None, "", [], 100000, 10000, 0, "rating")
    shown = {
        k: v
        for k, v in args.items()
        if k not in hide
        and v not in dull
        and (k, v) not in (("min_spice", 0), ("max_spice", 5))
    }
    detail = ", ".join(f"{k}={v}" for k, v in shown.items())
    if not r.ok:
        outcome = "needs a second yes" if r.needs_extra_confirmation else r.error
    elif r.order:
        outcome = r.order.status
    elif name in ("search_restaurants", "get_menu"):
        outcome = f"{len(r.items)} dishes"
    else:
        outcome = f"₹{r.total}"
    return f"{name}({detail}) → {outcome}"


def unknown(name, account):
    """A tool gave no answer. Read what was really saved before anyone tries again."""
    if name == "place_order":
        last = next(iter(account.orders()), None)
        if last and time.time() - last.placed_at < 120:
            return f"The reply got lost, but order {last.order_id} for ₹{last.total} was created. It won't be placed again."
        return "The reply got lost. I checked, and no order was created. Say checkout to review it again."
    if name == "add_to_cart":
        held = next((c for c in account.carts() if c["active"]), None)
        has = ", ".join(f"{i['quantity']} × {i['name']}" for i in held["items"]) if held else ""
        return f"The reply got lost. I checked, and your cart has {has or 'nothing in it'}."
    return "I couldn't check that just now, so I don't know what's available. Nothing changed. Shall I try again?"


async def chat(token, turn):
    queue = asyncio.Queue()
    account = Account(store.identify(token))

    async def produce():
        usage = {"patient": True} if turn.patient else {}
        state = {}
        try:
            async with (
                httpx.AsyncClient(
                    headers={"Authorization": "Bearer " + token}, trust_env=False
                ) as http,
                streamable_http_client(MCP_URL, http_client=http) as (read, write, _),
                ClientSession(read, write) as session,
            ):
                await session.initialize()

                async def call(name, **args):
                    try:
                        async with asyncio.timeout(TOOL_SECONDS):
                            res = await session.call_tool(name, args)
                    except TimeoutError:
                        res = None
                    if not res or not res.structuredContent:
                        await queue.put({"tool": name, "ok": False, "summary": f"{name} → no answer"})
                        raise Down(unknown(name, account))
                    result = Result.model_validate(res.structuredContent)
                    await queue.put(
                        {
                            "tool": name,
                            "ok": result.ok,
                            "summary": summarize(name, args, result),
                        }
                    )
                    if not result.ok and not result.needs_extra_confirmation:
                        raise Rejected(result.error)
                    return result

                def note(name, summary):
                    queue.put_nowait({"tool": name, "ok": True, "summary": summary})

                call.note = note
                try:
                    async with asyncio.timeout(540 if turn.patient else 120):
                        reply = await handle(turn, call, usage, session, account, state)
                except (planner.AgentError, TimeoutError) as e:
                    usage["error"] = str(e) or "Timeout"
                    reply = rules.Reply(text=usage["error"])
                for line in (reply.lead or reply.text).splitlines(keepends=True):
                    await queue.put({"delta": line})
                usage.pop("patient", None)
                await queue.put(
                    {
                        "message": reply.text,
                        "result": reply.result.model_dump() if reply.result else None,
                        **reply.model_dump(exclude={"text", "result", "kind", "facts"}),
                        "usage": usage,
                    }
                )
        except Exception:
            import logging

            logging.exception("Agent failed")
            await queue.put(
                {"error": "Agent unavailable. Check your cart before retrying."}
            )
        finally:
            await queue.put(None)

    task = asyncio.create_task(produce())
    try:
        while (event := await queue.get()) is not None:
            yield json.dumps(event) + "\n"
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
